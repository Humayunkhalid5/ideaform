"""Places that fit the idea: which kinds are shown, the rents read, and the one the plan uses."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone

import pytest

from app.schemas.blueprint import LaunchPlanResult, SupportProgram
from app.schemas.places import GeoPlace, Listing, PlaceNeeds, PlacesOut, Proof, Rental
from app.services.blueprint import agent, prompts, render
from app.services.llm.base import LLMError, LLMResult
from app.services.places import ecosystem, needs, rentals
from app.services.scrapers.fetcher import FetchResult
from app.services.scrapers.guard import Decision

G11 = {"id": "N9", "name": "Street 57", "label": "Street 57, G-11/2, G-11, Islamabad, Pakistan", "kind": "street",
       "lat": 33.668, "lon": 72.996}
LONDON = {"id": "N8", "name": "London", "label": "London, United Kingdom", "kind": "city", "lat": 51.5, "lon": -0.12}
SCHOOL = PlaceNeeds(needs_space=True, summary="A school needs a building of its own.",
                    not_needed="It does not need an incubator.", space_types=["building"],
                    min_area_sqm=200, max_area_sqm=600, must_have=["ground-floor classrooms"])
SOFTWARE_HOUSE = PlaceNeeds(needs_space=True, summary="A team needs desks.", space_types=["office"],
                            place_kinds=["incubator", "innovation", "coworking"])
HOME = PlaceNeeds(needs_space=False, summary="It runs from home.", space_types=["office"])


def _listing(name, category, offers_rent=False):
    return Listing(id=name, name=name, category=category, kind=category, lat=33.668, lon=72.996, distance_m=10,
                   address="Street 1, Islamabad", address_source="listed", offers_rent=offers_rent,
                   proofs=[Proof(source="website", url="https://x.example", snippet="words",
                                 checked_at=datetime.now(timezone.utc))])


ALL = PlacesOut(area_id="N9", radius_m=2500, wide_radius_m=10_000, fetched_at=datetime.now(timezone.utc),
                excluded=5, excluded_by={"company": 3, "rental": 2}, capped=4, capped_by={"company": 4},
                more_in=["company"], listings=[
                    _listing("NIC", "incubator"), _listing("NSTP", "innovation"), _listing("twinhub", "coworking"),
                    _listing("Agent", "rental"), _listing("Tower", "commercial"),
                    _listing("Plaza to let", "commercial", True), _listing("NUST", "university"),
                    _listing("Soft Ltd", "company")])


@pytest.fixture
def idea(monkeypatch):
    """The model's answer about the idea; ``state['calls']`` counts how often it was asked."""
    state = {"needs": SCHOOL, "calls": 0}

    def generate(_provider, _messages, schema, **_kwargs):
        assert schema is PlaceNeeds
        state["calls"] += 1
        if isinstance(state["needs"], Exception):
            raise state["needs"]
        return state["needs"].model_copy(deep=True), LLMResult(text="", model="fake", tokens_in=1, tokens_out=1)

    monkeypatch.setattr(needs, "get_llm", lambda: None)
    monkeypatch.setattr(needs, "generate_json", generate)
    return state


def _hit(number, price, area, lat=33.669, lon=72.997, locality="G-11", **extra):
    return {"externalID": str(number), "purpose": "for-rent", "price": price, "area": area, "title": f"Advert {number}",
            "_geoloc": {"lat": lat, "lng": lon}, "updatedAt": 1797959516, "contactName": "Somebody",
            "phoneNumber": {"mobile": "+92300"}, "location": [
                {"level": 0, "name": "Pakistan"}, {"level": 2, "name": "Islamabad"}, {"level": 3, "name": locality}],
            **extra}


def _html(hits, localities=()):
    props = {"hits": hits, "nbHits": 302, "links": {"subLocalities": [
        {"title": n, "slug": f"/islamabad/buildings-in-{n.lower()}"} for n in localities]}}
    links = "".join(f'<a href="/property/advert-{h["externalID"]}.html">x</a>' for h in hits if h["price"] != 7)
    data = json.dumps({"props": {"pageProps": props}})
    return f'{links}<script id="__NEXT_DATA__" type="application/json">{data}</script>'


@pytest.fixture
def portal(monkeypatch):
    state = {"allowed": True, "read": [], "pages": {
        "/islamabad/buildings-to-rent-3/": _html(
            [_hit(1, 900_000, 400), _hit(2, 300_000, 350), _hit(3, 5_000_000, 5_000), _hit(4, 7, 300),
             _hit(5, 100_000, 300, lat=34.5), _hit(6, 80_000, 300, rentFrequency="daily")], ["G-11", "F-6"]),
        "/islamabad/buildings-in-g-11/": _html([_hit(7, 350_000, 380), _hit(8, 350_000, 380), _hit(9, 400_000, 500)]),
    }}

    def fetch(url, **_kwargs):
        path = url.removeprefix("https://www.lamudi.pk")
        state["read"].append(path)
        body = state["pages"].get(path)
        return FetchResult(url=url, status=200, body=body.encode(), content_type="text/html") if body \
            else FetchResult(url=url, status=503, error="HTTP 503")

    class Robots:
        def check(self, url):
            return Decision(state["allowed"], None if state["allowed"] else "disallowed by robots.txt")

    monkeypatch.setattr(rentals, "fetch", fetch)
    monkeypatch.setattr(rentals.website, "_robots", lambda: Robots())
    return state


# ---------------------------------------------------------------- which kinds are shown


def test_a_school_sees_no_incubators_and_only_buildings_that_are_to_let():
    out = ecosystem.only(ALL, {"rental", "commercial"})
    assert [x.name for x in out.listings] == ["Agent", "Plaza to let"]
    assert (out.excluded, out.capped, out.more_in) == (2, 0, [])  # the counts are about the shown kinds too
    assert len(ALL.listings) == 8  # the shared result is untouched


def test_an_answer_never_contradicts_itself():
    assert needs._tidy(HOME.model_copy()).space_types == []
    assert needs._tidy(PlaceNeeds(needs_space=True, min_area_sqm=90, max_area_sqm=30)).min_area_sqm == 30


# ---------------------------------------------------------------- endpoints


@pytest.fixture
def school(client, auth):
    r = client.post("/projects", headers=auth, json={
        "title": "Special school", "category": "business", "idea_text": "A school for special children in Islamabad."})
    client.post(f"/projects/{r.json()['id']}/areas", json=G11, headers=auth)
    return r.json()


def test_the_idea_decides_the_kinds_and_is_asked_once(client, auth, school, idea, monkeypatch):
    asked = []
    monkeypatch.setattr(ecosystem, "places", lambda db, area, **kw: asked.append(kw["kinds"]) or ALL)
    base = f"/projects/{school['id']}"
    assert client.get(f"{base}/place-needs", headers=auth).json()["place_kinds"] == []
    assert client.get(f"{base}/areas/N9/places", headers=auth).status_code == 200
    assert asked == [{"rental", "commercial"}] and idea["calls"] == 1


def test_a_software_house_sees_startup_places(client, auth, school, idea, monkeypatch):
    idea["needs"] = SOFTWARE_HOUSE
    asked = []
    monkeypatch.setattr(ecosystem, "places", lambda db, area, **kw: asked.append(kw["kinds"]) or ALL)
    client.get(f"/projects/{school['id']}/areas/N9/places", headers=auth)
    assert asked == [{"incubator", "innovation", "coworking", "rental", "commercial"}]


def test_no_guess_when_the_model_does_not_answer(client, auth, school, idea):
    idea["needs"] = LLMError("busy")
    for path in ("place-needs", "areas/N9/places", "areas/N9/rentals"):
        assert client.get(f"/projects/{school['id']}/{path}", headers=auth).status_code == 503


def test_software_projects_have_no_map(client, auth, idea):
    r = client.post("/projects", headers=auth, json={
        "title": "Tutor app", "category": "software", "idea_text": "An app where students find tutors near campus."})
    base = f"/projects/{r.json()['id']}"
    assert client.post(f"{base}/areas", json=G11, headers=auth).status_code == 409
    for path in ("areas", "place-needs", "areas/N9/places", "areas/N9/rentals"):
        assert client.get(f"{base}/{path}", headers=auth).status_code == 409
    assert idea["calls"] == 0


# ---------------------------------------------------------------- rents


def test_rents_are_read_compared_and_kept(client, auth, other_auth, school, idea, portal):
    url = f"/projects/{school['id']}/areas/N9/rentals"
    out = client.get(url, headers=auth).json()
    assert out["status"] == "ok" and out["source"] == "Lamudi.pk" and out["advertised"] == 302
    # cheapest and most expensive are both listed; without a link, too far, not monthly, or posted twice: not
    assert [x["price"] for x in out["listings"]] == [300_000, 350_000, 400_000, 900_000, 5_000_000]
    assert portal["read"][1] == "/islamabad/buildings-in-g-11/"  # the area's own locality comes first
    assert [x["price"] for x in out["listings"] if x["best_value"]] == [300_000]
    assert not next(x for x in out["listings"] if x["price"] == 5_000_000)["size_fits"]
    assert out["listings"][0]["url"] == "https://www.lamudi.pk/property/advert-2.html"
    assert "Somebody" not in json.dumps(out) and "+92300" not in json.dumps(out)
    read = len(portal["read"])
    client.get(url, headers=auth)
    assert len(portal["read"]) == read  # today's adverts are not read again
    assert client.get(url, headers=other_auth).status_code == 404


def test_no_rents_are_made_up(client, auth, school, idea, portal):
    portal["allowed"] = False
    base = f"/projects/{school['id']}/areas"
    assert client.get(f"{base}/N9/rentals", headers=auth).json()["status"] == "busy" and portal["read"] == []
    client.post(base, json=LONDON, headers=auth)
    out = client.get(f"{base}/N8/rentals", headers=auth).json()
    assert out["status"] == "no_source" and out["listings"] == []


def test_a_home_business_needs_no_rent(db_session, portal):
    out = rentals.rentals(db_session, GeoPlace(**G11), HOME)
    assert out.status == "none" and portal["read"] == []


def _row(n, price, area, kind="building", metres=1000, updated="2026-12-20"):
    return Rental(id=str(n), title=f"T{n}", space_type=kind, price=price, currency="PKR", area_sqm=area,
                  locality=f"L{n}", lat=0, lon=0, distance_m=metres, url="https://x.example", updated=updated)


def test_best_value_is_cheap_but_good():
    today = date(2026, 12, 24)
    rows = [_row(1, 20_000, 400), _row(2, 300_000, 400, metres=9_500, updated="2026-08-01"), _row(3, 320_000, 400),
            _row(4, 700_000, 400), _row(5, 800_000, 450), _row(6, 90_000, 60), _row(7, 200_000, 300, kind="office")]
    wanted = SCHOOL.model_copy(update={"space_types": ["building", "office"]})
    out = {x.id: x for x in rentals.compare(rows, wanted, 10_000, today)}
    assert [i for i, x in out.items() if x.best_value] == ["3"]  # not the far, old advert that is a little cheaper
    assert out["1"].price_check and not out["6"].size_fits  # a rent that cannot be right; too small
    assert "2 of the other 3" in out["3"].reason
    assert list(out) == ["1", "6", "7", "2", "3", "4", "5"]  # all listed, cheapest first


# ---------------------------------------------------------------- the launch plan


def test_the_plan_uses_only_the_best_value(client, auth, school, idea, portal, db_session):
    from app.models.project import Project, ProjectVersion

    project = db_session.get(Project, __import__("uuid").UUID(school["id"]))
    version = db_session.get(ProjectVersion, project.current_version_id)
    place = agent.premises_plan(db_session, project, version)
    assert place.rent == "PKR 300,000" and not place.startup_places
    told = prompts.place_block(place)
    assert "PKR 300,000" in told and "Do not suggest incubators" in told and "900,000" not in told
    text = render.render_launch_plan(LaunchPlanResult(location="Islamabad", place=place, premises=["Visit it"]), [], [])
    assert "| [Advert 2](https://www.lamudi.pk/property/advert-2.html) | G-11, Islamabad | 350 m²" in text
    assert "ncubator" not in text.replace(SCHOOL.not_needed, "") and "Places to work from" not in text
    assert "900,000" not in text and "Understanding page" in text


def test_searches_for_the_plan_follow_the_place():
    project = type("P", (), {"title": "School", "location": "Islamabad"})()
    text = " ".join(agent.local_support_queries(project, {}, startup=False))
    assert "incubator" not in text and "coworking" not in text and "grants" in text
    assert "incubators" in " ".join(agent.local_support_queries(project, {}))


def test_an_incubator_the_model_adds_anyway_is_dropped():
    assert {"incubator", "accelerator", "coworking"} == prompts.STARTUP_ONLY
    kept = [p for p in [SupportProgram(name="A", kind="incubator"), SupportProgram(name="B", kind="grant")]
            if p.kind not in prompts.STARTUP_ONLY]
    assert [p.name for p in kept] == ["B"]


def test_the_plan_names_the_same_startup_places_as_the_map(monkeypatch):
    hub, desk = _listing("Hub", "incubator"), _listing("Desk", "coworking")
    asked = []

    def places(_db, area, *, kinds, **_kw):
        asked.append((area.id, kinds))
        return PlacesOut.model_construct(listings=[hub, desk])

    monkeypatch.setattr(agent.ecosystem, "places", places)
    monkeypatch.setattr(agent.openweb, "local_places", lambda _db, place: [{"name": place}])
    found = agent.support_places(None, [GeoPlace(**G11)], "G-11")
    assert [(x["kind"], x["name"]) for x in found] == [("incubator", "Hub"), ("workspace", "Desk")]
    assert asked == [("N9", needs.STARTUP_KINDS)]
    assert agent.support_places(None, [], "G-11") == [{"name": "G-11"}]  # no saved area: searched by name
