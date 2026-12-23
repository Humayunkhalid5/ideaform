# Areas and the ecosystem map

The Location section of the Understanding tab: search for areas, compare up to six on a map, and
read what is around each one. Business and Technology projects have it; Software projects have no location,
map or places (the endpoints answer 409). Everything uses free services without a key or an account.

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

## What this idea needs

`services/places/needs.py` reads the user's own text and decides which kind of place the venture needs, how
large, and whether incubators, innovation hubs or coworking help it (`GET /projects/{id}/place-needs`,
one strong-tier call, cached per text). There is no list of business types: a school or a shop rents
premises, a technology team can also use an incubator, a home business needs nothing. When the model cannot
answer, the page says so (503) and never guesses. `/places` returns only the kinds the idea needs.

## Places to rent

`services/places/rentals.py` (`GET /projects/{id}/areas/{area_id}/rentals`) reads public rent adverts of
the needed kinds around the area: price, size, locality, date and link, kept 24 hours, without
advertisers' names or phone numbers. `rentals.json` names the source and its cities (Lamudi.pk,
Pakistani cities only; robots.txt is checked on every read). Elsewhere the status is `no_source` and no price is shown.

- At most nine pages are read, the area's own locality first, so the list is the nearest adverts, not all of them.
- `size_fits` compares with the size the idea needs. `price_check` marks a rent per m² under 25% of the usual one.
- One advert is `best_value`: right type and size, not suspicious, not above the median rent, then low
  rent, short distance and a recent date. It is the only property the launch plan uses.
- Adverts are placed at their locality, so distances and pins are approximate.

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

Tests: `tests/test_places.py`, `tests/test_place_needs.py` (all HTTP mocked).
