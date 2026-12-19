"""Free, keyless geocoding on OpenStreetMap data.

* **Photon** (photon.komoot.io) answers search-as-you-type. Nominatim's usage policy forbids
  autocomplete, so typing never reaches it.
* **Open-Meteo** (GeoNames, no key) stands in while typing when Photon is busy or throttles us;
  after a refused connection Photon is left alone for a quarter of an hour.
* **Nominatim** resolves a device position to an address (one lookup per click), looks up the
  addresses of mapped objects in batches of 50, and is the fallback for a finished search.
  At most one request per second for the whole application, behind a lock.

Answers are kept in memory only: a device position is never written to the cache table.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict

import httpx

from app.schemas.places import GeoPlace
from app.services.research import openweb, sources

logger = logging.getLogger(__name__)

OPEN_METEO = "https://geocoding-api.open-meteo.com/v1/search"
PHOTON_REVERSE = "https://photon.komoot.io/reverse"
NOMINATIM_REVERSE = "https://nominatim.openstreetmap.org/reverse"
NOMINATIM_LOOKUP = "https://nominatim.openstreetmap.org/lookup"
MEMORY_TTL = 24 * 3600
MEMORY_SIZE = 2_000
LOOKUP_BATCH = 50  # Nominatim's documented maximum

# things that are not areas somebody would set up in
_NOT_AREAS = {"cemetery", "toilets", "bus_stop", "bench", "atm", "parking"}


class GeocoderDown(RuntimeError):
    """No geocoder answered (different from "answered, nothing found")."""


class _Memory:
    """Small thread-safe cache with a time limit."""

    def __init__(self) -> None:
        self._items: OrderedDict[str, tuple[float, object]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str):
        with self._lock:
            row = self._items.get(key)
            if row is None or time.monotonic() - row[0] > MEMORY_TTL:
                return None
            self._items.move_to_end(key)
            return row[1]

    def put(self, key: str, value: object) -> None:
        with self._lock:
            self._items[key] = (time.monotonic(), value)
            while len(self._items) > MEMORY_SIZE:
                self._items.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


memory = _Memory()


def nominatim_get(client: httpx.Client, url: str, params: dict):
    """One Nominatim request, at most one per second for this process (usage policy)."""
    with openweb._nominatim_lock:
        wait = 1.1 - (time.monotonic() - openweb._nominatim_last[0])
        if wait > 0:
            sources._sleep(wait)
        try:
            resp = client.get(url, params={"format": "jsonv2", "addressdetails": 1, "accept-language": "en", **params})
        finally:
            openweb._nominatim_last[0] = time.monotonic()
    resp.raise_for_status()
    return resp.json()


def _join(parts: list[str | None], limit: int = 200) -> str:
    """Comma-joined parts, without one that repeats an earlier part."""
    out: list[str] = []
    for part in parts:
        text = (part or "").strip()
        if text and text.lower() not in {p.lower() for p in out}:
            out.append(text)
    return ", ".join(out)[:limit]


# ------------------------------------------------------------------ Photon


def photon_place(feature: dict) -> GeoPlace | None:
    props = feature.get("properties") or {}
    coords = (feature.get("geometry") or {}).get("coordinates") or []
    if len(coords) != 2 or props.get("osm_value") in _NOT_AREAS:
        return None
    street = " ".join(p for p in (props.get("street"), props.get("housenumber")) if p)
    name = (props.get("name") or street or "").strip()
    if not name:
        return None
    label = _join([name, street, props.get("locality"), props.get("district"), props.get("city"),
                   props.get("state"), props.get("country")])
    ext = props.get("extent")  # west, north, east, south
    return GeoPlace(
        id=f"{props.get('osm_type', 'N')}{props.get('osm_id', 0)}", name=name[:120], label=label,
        kind=str(props.get("type") or "place")[:40], lat=coords[1], lon=coords[0],
        bbox=(ext[3], ext[1], ext[0], ext[2]) if ext and len(ext) == 4 else None,
    )


def _photon_search(client: httpx.Client, query: str, limit: int, near: tuple[float, float] | None) -> list[GeoPlace]:
    params: dict = {"q": query, "limit": limit + 4, "lang": "en"}
    if near:  # results near the areas already chosen come first
        params |= {"lat": round(near[0], 2), "lon": round(near[1], 2)}
    resp = client.get(openweb.PHOTON, params=params, timeout=httpx.Timeout(6, connect=2.5))
    resp.raise_for_status()
    out: list[GeoPlace] = []
    for feature in resp.json().get("features") or []:
        place = photon_place(feature)
        if place and place.label.lower() not in {p.label.lower() for p in out}:
            out.append(place)
    return out[:limit]


# ------------------------------------------------------------------ Nominatim


def nominatim_label(row: dict) -> tuple[str, str]:
    """(short name, full label) of a Nominatim row."""
    a = row.get("address") or {}
    local = [a.get(k) for k in ("neighbourhood", "residential", "quarter", "suburb", "city_district")]
    city = a.get("city") or a.get("town") or a.get("village") or a.get("municipality") or a.get("county")
    name = (row.get("name") or next((p for p in local if p), "") or a.get("road") or city or "").strip()
    return name, _join([name, *local[:4], city, a.get("state"), a.get("country")])


def nominatim_place(row: dict) -> GeoPlace | None:
    name, label = nominatim_label(row)
    if not name or not label:
        return None
    box = row.get("boundingbox")
    return GeoPlace(
        id=f"{(row.get('osm_type') or 'n')[0].upper()}{row.get('osm_id', 0)}", name=name[:120], label=label,
        kind=str(row.get("addresstype") or row.get("type") or "place")[:40],
        lat=float(row["lat"]), lon=float(row["lon"]),
        bbox=tuple(float(x) for x in box) if box and len(box) == 4 else None,
    )


# ------------------------------------------------------------------ public functions

_photon_rest = [0.0]  # monotonic time until which Photon is left alone


def photon_resting() -> bool:
    return time.monotonic() < _photon_rest[0]


def _rest_photon(exc: Exception) -> None:
    """A refused or dropped connection means "slow down": stop asking for a while."""
    code = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else 0
    throttled = isinstance(exc, (httpx.ConnectTimeout, httpx.ConnectError)) or code in (403, 429)
    _photon_rest[0] = time.monotonic() + (900 if throttled else 30)
    logger.info("photon rests after %s", type(exc).__name__)


def _open_meteo_search(client: httpx.Client, query: str, limit: int, near: tuple[float, float] | None
                       ) -> list[GeoPlace]:
    """Towns and districts by name prefix. It matches one name only, so "gulberg lahore" is
    looked up as "gulberg" and kept where the other words appear in the full label."""
    words = query.replace(",", " ").split()
    for take in range(len(words), max(0, len(words) - 3), -1):
        name, rest = " ".join(words[:take]), [w.lower() for w in words[take:]]
        resp = client.get(OPEN_METEO, params={"name": name, "count": 20 if rest else limit + 4,
                                              "language": "en", "format": "json"}, timeout=5)
        resp.raise_for_status()
        out: list[GeoPlace] = []
        for row in resp.json().get("results") or []:
            code = str(row.get("feature_code") or "")
            label = _join([row.get("name"), row.get("admin3"), (row.get("admin2") or "").removesuffix(" District"),
                           row.get("admin1"), row.get("country")])
            if not code.startswith(("PPL", "ADM")) or any(w not in label.lower() for w in rest):
                continue
            if label.lower() in {p.label.lower() for p in out}:
                continue
            kind = "district" if code == "PPLX" else "city" if code.startswith(("PPLA", "PPLC")) else "place"
            out.append(GeoPlace(id=f"G{row['id']}", name=str(row["name"])[:120], label=label, kind=kind,
                                lat=row["latitude"], lon=row["longitude"]))
        if out:
            if near:
                out.sort(key=lambda p: round(abs(p.lat - near[0]) + abs(p.lon - near[1])))
            return out[:limit]
    return []


def lookup(query: str, near: tuple[float, float]) -> list[GeoPlace]:
    """An address the pipeline looks up itself: Nominatim only (one per second), so a batch
    never uses up the goodwill of the service people type against."""
    key = f"l|{query.lower()}"
    hit = memory.get(key)
    if hit is not None:
        return hit
    lat, lon = near
    with openweb._client() as client:
        try:
            rows = nominatim_get(client, openweb.NOMINATIM, {
                "q": query, "limit": 4, "viewbox": f"{lon - .4:.2f},{lat + .4:.2f},{lon + .4:.2f},{lat - .4:.2f}"})
        except Exception as exc:  # noqa: BLE001
            raise GeocoderDown from exc
    found = [p for p in map(nominatim_place, rows) if p]
    memory.put(key, found)
    return found


def suggest(query: str, *, limit: int = 6, near: tuple[float, float] | None = None, final: bool = False
            ) -> tuple[list[GeoPlace], str]:
    """Matching places and the geocoder that answered.

    ``final`` marks a finished search (Enter, or a saved location): only then may Nominatim
    stand in when Photon has no answer.
    """
    query = " ".join(query.split())
    if len(query) < 2:
        return [], ""
    key = f"s|{query.lower()}|{limit}|{final}|{(round(near[0]), round(near[1])) if near else ''}"
    hit = memory.get(key)
    if hit is not None:
        return hit
    answered = False
    with openweb._client() as client:
        if not photon_resting():
            try:
                found = _photon_search(client, query, limit, near)
                answered = True
                if found:
                    memory.put(key, (found, "photon"))
                    return found, "photon"
            except Exception as exc:  # noqa: BLE001 - fall through to the next geocoder
                _rest_photon(exc)
        if final:
            try:
                rows = nominatim_get(client, openweb.NOMINATIM, {"q": query, "limit": limit})
                places = [p for p in (nominatim_place(r) for r in rows) if p]
                memory.put(key, (places, "nominatim"))
                return places, "nominatim"
            except Exception as exc:  # noqa: BLE001
                logger.info("nominatim search failed: %s", type(exc).__name__)
        if not answered:
            try:
                found = _open_meteo_search(client, query, limit, near)
                if found:
                    memory.put(key, (found, "open-meteo"))
                return found, "open-meteo"
            except Exception as exc:  # noqa: BLE001
                logger.info("open-meteo search failed: %s", type(exc).__name__)
    if not answered:
        raise GeocoderDown
    return [], "photon"


def reverse(lat: float, lon: float) -> GeoPlace | None:
    """The neighbourhood at a device position; the point stays exactly where the device is."""
    key = f"r|{lat:.4f}|{lon:.4f}"
    hit = memory.get(key)
    if hit is not None:
        return hit
    place, answered = None, False
    with openweb._client() as client:
        try:
            row = nominatim_get(client, NOMINATIM_REVERSE, {"lat": f"{lat:.5f}", "lon": f"{lon:.5f}", "zoom": 16})
            answered = True
            place = nominatim_place(row) if "error" not in row else None
        except Exception as exc:  # noqa: BLE001
            logger.info("nominatim reverse failed: %s", type(exc).__name__)
        if place is None and not photon_resting():
            try:
                resp = client.get(PHOTON_REVERSE, params={"lat": f"{lat:.5f}", "lon": f"{lon:.5f}", "lang": "en"},
                                  timeout=8)
                resp.raise_for_status()
                answered = True
                place = next((p for p in map(photon_place, resp.json().get("features") or []) if p), None)
            except Exception as exc:  # noqa: BLE001
                _rest_photon(exc)
    if not answered:
        raise GeocoderDown
    if place is None:
        return None
    place = place.model_copy(update={"id": f"@{lat:.4f},{lon:.4f}", "lat": lat, "lon": lon, "bbox": None,
                                     "kind": "current position", "origin": "device"})
    memory.put(key, place)
    return place


def addresses(client: httpx.Client, osm_ids: list[str]) -> dict[str, dict]:
    """Address parts of mapped objects ("N12", "W7"...), 50 per Nominatim request."""
    out: dict[str, dict] = {}
    for start in range(0, len(osm_ids), LOOKUP_BATCH):
        batch = osm_ids[start : start + LOOKUP_BATCH]
        try:
            rows = nominatim_get(client, NOMINATIM_LOOKUP, {"osm_ids": ",".join(batch)})
        except Exception as exc:  # noqa: BLE001 - listings with a full address of their own remain
            logger.warning("nominatim address lookup failed: %s", type(exc).__name__)
            continue
        for row in rows:
            out[f"{(row.get('osm_type') or 'n')[0].upper()}{row.get('osm_id')}"] = row.get("address") or {}
    return out


def point_address(client: httpx.Client, lat: float, lon: float) -> dict:
    """Address parts at a point, for entries that are not OpenStreetMap objects."""
    try:
        row = nominatim_get(client, NOMINATIM_REVERSE, {"lat": f"{lat:.5f}", "lon": f"{lon:.5f}", "zoom": 17})
        return row.get("address") or {}
    except Exception as exc:  # noqa: BLE001
        logger.info("nominatim point address failed: %s", type(exc).__name__)
        return {}
