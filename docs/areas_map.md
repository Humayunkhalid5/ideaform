# Areas and the ecosystem map

The Location section of the Understanding tab: search for areas, compare up to six on a map, and
read what is around each one. Everything uses free services without a key or an account.

## Flow

1. **Search** (`GET /geo/suggest`, `components/areas/PlaceSearch.tsx`). Typing asks Photon
   (OpenStreetMap data). If Photon refuses or drops connections it is left alone for 15 minutes and
   Open-Meteo (GeoNames) answers instead. Nominatim's policy forbids autocomplete, so it is only
   asked for a finished search (Enter, "Search the whole map").
2. **Current position** (`GET /geo/reverse`): browser geolocation, then Nominatim. The browser
   allows it on `localhost` and https only. A position is kept in memory, and saved only when the
   area is added to the project.
3. **Areas** (`/projects/{id}/areas`, column `projects.areas`, migration `0010`). The first area is
   the project's location; changing it marks the specification as changed. Adding one to compare
   does not.
4. **Places** (`GET /projects/{id}/areas/{area_id}/places`, `services/places/`). First call: Overpass
   and Wikidata, classified by rules (`classify.py`). With `web=true` also the places' own websites
   (`website.py`, robots.txt respected) and operators' pages (`directory.py`, `directory.json`).
   `pending` means some pages are still being read: the same request again returns the rest.

## What may be listed

A listing needs a name, a street or sector with a town, and at least one proof: a URL plus words
copied from it. No model writes any of it. `address_source: mapped` means the address was read from
the place's map position; `approximate` means the pin was placed from a written address.
Property portals that refuse automated reading (Zameen, Graana) are not read.

`directory.json` holds page addresses only, never facts: a page that stops saying what it should
drops out by itself. Raise `CACHE_VERSION` in `ecosystem.py` when the rules or the shape change.

## Map

Leaflet with the standard OpenStreetMap tiles, loaded in the browser only (`next/dynamic`,
`ssr: false`). CARTO's Positron and Dark Matter print "API key required" on tiles requested without
a key (seen 2026-12-19), so the light and dark looks are CSS filters (`.if-map` in `globals.css`).
Pin colours are the `--if-pin-*` tokens, always paired with the category's icon (`lib/places.ts`).

Limits: at most one Nominatim request per second for the whole application, one Overpass query at a
time. The public OpenStreetMap tile server is for modest use; a busy deployment needs its own tiles.

Tests: `tests/test_places.py` (all HTTP mocked).
