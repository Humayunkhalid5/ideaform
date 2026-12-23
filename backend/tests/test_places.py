"""Areas on the map: geocoding, the mapped ecosystem, website proofs and the area endpoints (mocked HTTP)."""

from __future__ import annotations

import json

import httpx
import pytest

from app.schemas.places import GeoPlace, PlaceNeeds
from app.services.places import classify, directory, ecosystem, geocoder, needs, website
from app.services.research import openweb

GULBERG = {"id": "N1", "name": "Gulberg", "label": "Gulberg, Lahore, Punjab, Pakistan", "kind": "district",
           "lat": 31.5120, "lon": 74.3430}
JOHAR = {"id": "R2", "name": "Johar Town", "label": "Johar Town, Lahore, Punjab, Pakistan", "kind": "district",
         "lat": 31.4697, "lon": 74.2728}


def _feature(name, osm_id, lat, lon, **props):
    return {"properties": {"osm_type": "N", "osm_id": osm_id, "name": name, "type": "district", "city": "Lahore",
                           "country": "Pakistan", **props}, "geometry": {"coordinates": [lon, lat]}}


OSM = {"elements": [
    {"type": "node", "id": 10, "lat": 31.5130, "lon": 74.3440, "timestamp": "2025-04-08T00:00:00Z",
     "tags": {"name": "Colossal Offices", "office": "coworking", "addr:housenumber": "141", "addr:street": "MM Alam Road",
              "addr:city": "Lahore", "website": "https://colossal.example"}},
    {"type": "way", "id": 11, "center": {"lat": 31.5140, "lon": 74.3450},
     "tags": {"name": "Ali Tower", "building": "commercial"}},
    {"type": "node", "id": 12, "lat": 31.5150, "lon": 74.3460, "tags": {"name": "No Address Plaza", "shop": "mall"}},
    {"type": "node", "id": 13, "lat": 31.5150, "lon": 74.3460, "tags": {"office": "coworking"}},  # unnamed
    {"type": "node", "id": 14, "lat": 31.9000, "lon": 74.9000, "tags": {"name": "Far Hub", "office": "coworking"}},
    {"type": "node", "id": 15, "lat": 31.5131, "lon": 74.3441, "tags": {"name": "Smile Dental", "building": "commercial",
                                                                        "amenity": "dentist"}},
]}
LOOKUP = [
    {"osm_type": "way", "osm_id": 11, "address": {"road": "MM Alam Road", "suburb": "Gulberg III", "city": "Lahore",
                                                  "country_code": "pk", "postcode": "54660"}},
    {"osm_type": "node", "osm_id": 12, "address": {"country": "Pakistan", "country_code": "pk"}},
]


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    geocoder.memory.clear()
    monkeypatch.setattr(geocoder, "_photon_rest", [0.0])
    monkeypatch.setattr(openweb.time, "sleep", lambda s: None)
    monkeypatch.setattr(directory, "near", lambda lat, lon, seconds: ([], True))


@pytest.fixture
def web(monkeypatch):
    """Answers for every public service, and the list of hosts that were called."""
    calls: list[str] = []
    state = {"overpass": OSM, "photon": [_feature("Gulberg", 1, 31.5120, 74.3430)]}

    def handle(request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        calls.append(host + path)
        if host == "photon.komoot.io" and state["photon"] is not None:
            return httpx.Response(200, json={"features": state["photon"]})
        if host == "nominatim.openstreetmap.org" and path == "/lookup":
            return httpx.Response(200, json=LOOKUP)
        if host == "nominatim.openstreetmap.org" and path == "/reverse":
            return httpx.Response(200, json={"osm_type": "way", "osm_id": 9, "lat": "31.6", "lon": "74.4", "address": {
                "road": "Main Boulevard", "suburb": "Gulberg II", "city": "Lahore", "country": "Pakistan"}})
        if host == "nominatim.openstreetmap.org":
            return httpx.Response(200, json=[{"osm_type": "relation", "osm_id": 5, "lat": "31.5", "lon": "74.3",
                                              "name": "Lahore", "address": {"city": "Lahore", "country": "Pakistan"}}])
        if path.endswith("/interpreter") and state["overpass"] is not None:
            return httpx.Response(200, json=state["overpass"])
        if host == "geocoding-api.open-meteo.com" and state.get("meteo"):
            rows = [r for r in state["meteo"] if r["name"].lower().startswith(request.url.params["name"].lower())]
            return httpx.Response(200, json={"results": rows} if rows else {})
        if host == "query.wikidata.org":
            return httpx.Response(200, json={"results": {"bindings": []}})
        return httpx.Response(503)

    monkeypatch.setattr(openweb, "_client", lambda: httpx.Client(transport=httpx.MockTransport(handle)))
    state["calls"] = calls
    return state


# ---------------------------------------------------------------- geocoding


def test_typing_uses_photon_only_and_is_remembered(web):
    places, used = geocoder.suggest("gulberg la")
    assert used == "photon" and places[0].label == "Gulberg, Lahore, Pakistan"
    geocoder.suggest("Gulberg  LA")
    assert web["calls"] == ["photon.komoot.io/api/"]
    # Nominatim's policy forbids autocomplete: with Photon down, typing fails and never falls back to it
    web["photon"] = None
    with pytest.raises(geocoder.GeocoderDown):
        geocoder.suggest("johar")
    assert not any("nominatim" in c for c in web["calls"])
    places, used = geocoder.suggest("johar", final=True)  # a finished search may
    assert used == "nominatim" and places[0].name == "Lahore"


def test_device_position_keeps_its_own_point(web):
    place = geocoder.reverse(31.52041, 74.35871)
    assert (place.lat, place.lon, place.origin) == (31.52041, 74.35871, "device")
    assert place.label == "Gulberg II, Lahore, Pakistan"


def test_a_throttling_photon_is_left_alone_while_typing_goes_on(web):
    web["photon"] = None
    web["meteo"] = [{"id": 7, "name": "Gulberg", "feature_code": "PPLX", "latitude": 31.53, "longitude": 74.35,
                     "admin2": "Lahore District", "admin1": "Punjab", "country": "Pakistan"},
                    {"id": 8, "name": "Gulberg", "feature_code": "PPL", "latitude": 33.5, "longitude": 73.0,
                     "admin2": "Rawalpindi District", "admin1": "Punjab", "country": "Pakistan"}]
    places, used = geocoder.suggest("gulberg lahore")
    assert used == "open-meteo" and [p.label for p in places] == ["Gulberg, Lahore, Punjab, Pakistan"]
    geocoder.suggest("gulberg r")
    assert sum("photon" in c for c in web["calls"]) == 1
    assert not any("nominatim" in c for c in web["calls"])


# ---------------------------------------------------------------- listings


def test_listings_have_address_distance_and_proof(db_session, web):
    out = ecosystem.places(db_session, GeoPlace(**GULBERG))
    assert [x.name for x in out.listings] == ["Colossal Offices", "Ali Tower"]
    first, tower = out.listings
    assert first.category == "coworking" and first.address == "141 MM Alam Road, Lahore"
    assert 100 < first.distance_m < 200
    assert first.proofs[0].url == "https://www.openstreetmap.org/node/10"
    assert "office=coworking" in first.proofs[0].snippet and first.proofs[0].updated == "2025-04-08"
    assert tower.address == "MM Alam Road, Gulberg III, Lahore, 54660" and tower.address_source == "mapped"
    assert out.excluded == 1  # "No Address Plaza": no street, sector or town
    n = len(web["calls"])
    ecosystem.places(db_session, GeoPlace(**GULBERG))
    assert len(web["calls"]) == n  # cached


def test_a_busy_map_server_is_reported_and_not_kept(db_session, web):
    web["overpass"] = None
    out = ecosystem.places(db_session, GeoPlace(**GULBERG))
    assert out.listings == [] and out.partial and "busy" in out.notices[0]
    web["overpass"] = OSM
    assert len(ecosystem.places(db_session, GeoPlace(**GULBERG)).listings) == 2


def test_an_error_inside_a_200_answer_is_not_an_empty_area(db_session, web):
    web["overpass"] = {"elements": [], "remark": "runtime error: Query timed out"}
    assert ecosystem.places(db_session, GeoPlace(**GULBERG)).partial


def test_website_sentence_is_copied_and_marks_rentals(db_session, web, monkeypatch):
    pages = {"https://colossal.example": (
        "https://colossal.example/",
        ["Colossal Offices | Lahore", "Private offices and dedicated desks for rent from PKR 18,000 per month."], [])}
    monkeypatch.setattr(website, "_read", lambda url, raw=False: pages.get(url))
    out = ecosystem.places(db_session, GeoPlace(**GULBERG), web=True)
    first = out.listings[0]
    assert out.websites_checked and out.websites_read == 1 and first.offers_rent
    assert [p.source for p in first.proofs] == ["website", "openstreetmap"]
    assert first.proofs[0].snippet == "Private offices and dedicated desks for rent from PKR 18,000 per month."


def test_a_domain_that_now_belongs_to_someone_else_proves_nothing(monkeypatch):
    monkeypatch.setattr(website, "_read", lambda url, raw=False: (
        url, ["Best casino bonus offers and office space for rent"], []))
    assert website.prove("https://x.example", name="Colossal Offices", category="coworking",
                         kind="Coworking space", places=set()) is None


def test_classification_rules():
    assert classify.classify({"name": "Plan9 Incubator", "office": "yes"})[0] == "incubator"
    assert classify.classify({"name": "Arfa Software Technology Park", "office": "yes"})[0] == "innovation"
    assert classify.classify({"name": "Bravo Estate", "office": "estate_agent"}) == ("rental", "Real estate agent")
    assert classify.classify({"name": "A Parking", "amenity": "university"}) is None
    assert classify.classify({"name": "Smile Dental", "building": "commercial", "amenity": "dentist"}) is None
    assert not classify.offers_space("We rent cars in Lahore", "Coworking space")
    assert website.in_country("https://x.com.pk", "pk") and website.in_country("https://x.io", "pk")
    assert not website.in_country("https://unimtech.edu.sl", "pk")


def test_an_urdu_street_uses_the_maps_english_name():
    mapped = {"road": "Jail Road", "suburb": "Gulberg", "city": "Lahore"}
    assert ecosystem.build_address({"addr:street": "جیل روڈ", "addr:city": "لاہور"}, mapped)[0] == "Jail Road, Gulberg, Lahore"
    assert ecosystem.build_address({"addr:street": "جیل روڈ", "addr:city": "Lahore"}, {})[0] == "جیل روڈ, Lahore"


# ---------------------------------------------------------------- operators' own pages


def test_branch_address_is_never_the_head_office_or_another_city():
    footer = "Vogue Towers, MM Alam Road, Gulberg III, Lahore"
    assert directory.page_address(["DHA is great", footer], "lahore", {footer}, "One") is None
    assert directory.page_address([footer], "lahore", {footer}, "Vogue") == footer
    assert directory.page_address(["pin 58-A2, Gulberg III, Lahore", "58-A2 Tipu Rd, Block A 2 Gulberg III"],
                                  "lahore") == "58-A2 Tipu Rd, Block A 2 Gulberg III, Lahore"
    prose = "In the heart of the prestigious Defence Town, an exciting hub of creativity awaits"
    assert directory.page_address([prose], "lahore") is None
    assert directory.page_city(["Clifton, Karachi", "Karachi offices", "Lahore"]) == "karachi"
    assert directory.branch_name("Kickstart", "Kickstart | Gulberg 62-C2", "https://k.example/x", "lahore"
                                 ) == "Kickstart Gulberg 62-C2"


def test_operator_pages_read_late_are_shared_and_picked_up(monkeypatch):
    import threading

    monkeypatch.undo()
    geocoder.memory.clear()
    gate, calls = threading.Event(), []
    found = directory.Found("Hub", "coworking", "Coworking space", "1 Main Road, Lahore", 31.51, 74.34,
                            "https://hub.example", "Desks for rent", True)

    def slow(entry, *args):
        calls.append(entry)
        gate.wait(10)
        return [found]

    monkeypatch.setattr(directory, "_operator", slow)
    monkeypatch.setattr(directory, "_single", slow)
    assert directory.near(31.51, 74.34, 0.05) == ([], False)
    started = len(calls)
    directory.near(31.47, 74.27, 0.05)  # another area of the city, meanwhile: nothing is read twice
    assert len(calls) == started
    gate.set()
    places, complete = directory.near(31.51, 74.34, 5)
    assert complete and places and len(calls) <= 8
    geocoder.memory.clear()


def test_directory_file_only_points_at_pages():
    data = json.loads((directory.Path(directory.__file__).with_name("directory.json")).read_text(encoding="utf-8"))
    for entry in data["pages"]:
        assert entry["url"].startswith("https://") and entry["city"] in data["cities"]
        assert not {"address", "snippet", "lat", "lon"} & set(entry)


# ---------------------------------------------------------------- endpoints


@pytest.fixture
def project(client, auth, monkeypatch):
    """A business whose team needs a workspace (a software project has no map)."""
    monkeypatch.setattr(needs, "needs_for", lambda db, project, version: PlaceNeeds(
        needs_space=True, space_types=["office"], place_kinds=["incubator", "coworking"]))
    return client.post("/projects", headers=auth, json={
        "title": "Software house", "category": "business",
        "idea_text": "A software house that builds stock systems for factories."}).json()


def test_areas_add_compare_main_and_remove(client, auth, other_auth, project, web):
    base = f"/projects/{project['id']}/areas"
    assert client.get(base, headers=auth).json() == {"areas": [], "location": None}
    r = client.post(base, json=GULBERG, headers=auth)
    assert r.status_code == 201 and r.json()["location"] == GULBERG["label"]
    assert len(client.post(base, json=GULBERG, headers=auth).json()["areas"]) == 1  # no duplicates
    spec = client.get(f"/projects/{project['id']}", headers=auth).json()["analysis"]["spec_changed_at"]
    r = client.post(base, json=JOHAR, headers=auth)
    assert [a["id"] for a in r.json()["areas"]] == ["N1", "R2"] and r.json()["location"] == GULBERG["label"]
    # a second area to compare does not make the analysis run again; changing the main one does
    assert client.get(f"/projects/{project['id']}", headers=auth).json()["analysis"]["spec_changed_at"] == spec
    r = client.post(f"{base}/R2/main", headers=auth)
    assert r.json()["location"] == JOHAR["label"]
    assert client.get(f"/projects/{project['id']}", headers=auth).json()["analysis"]["spec_changed_at"] != spec

    found = client.get(f"{base}/N1/places", headers=auth).json()
    # Ali Tower is a commercial building, but no source says that anything in it is to let
    assert {x["name"] for x in found["listings"]} == {"Colossal Offices"}
    assert all(x["proofs"][0]["url"].startswith("https://") and x["proofs"][0]["snippet"] for x in found["listings"])
    assert client.get(f"{base}/nope/places", headers=auth).status_code == 404
    assert client.get(f"{base}/N1/places", headers=other_auth).status_code == 404
    assert client.get("/geo/suggest?q=gulberg").status_code == 401

    client.delete(f"{base}/R2", headers=auth)
    r = client.delete(f"{base}/N1", headers=auth)
    assert r.json() == {"areas": [], "location": None}


def test_a_saved_location_becomes_the_first_area(client, auth, project, web):
    client.patch(f"/projects/{project['id']}", json={"location": "Gulberg, Lahore"}, headers=auth)
    r = client.get(f"/projects/{project['id']}/areas", headers=auth).json()
    assert r["areas"][0]["label"] == "Gulberg, Lahore" and r["location"] == "Gulberg, Lahore"


def test_geocoder_outage_is_a_clear_503(client, auth, web):
    web["photon"] = None
    r = client.get("/geo/suggest?q=gulberg", headers=auth)
    assert r.status_code == 503 and "not answering" in r.json()["detail"]
