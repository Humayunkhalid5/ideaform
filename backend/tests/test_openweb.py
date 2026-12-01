"""Keyless discovery: Wikipedia + Hacker News search, OpenStreetMap places (mocked HTTP)."""

from __future__ import annotations

import httpx

from app.services.research import openweb
from app.services.research.openweb import OpenWebProvider, keywords, local_places

WIKI = {"query": {"search": [
    {"title": "Specialty coffee", "snippet": "<span class=\"searchmatch\">Coffee</span> roasted for pickup"},
    {"title": "Coffeehouse", "snippet": "A coffeehouse serves coffee for pickup"},
    {"title": "NFU Mutual", "snippet": "An insurance company that mentions ordering"},
]}}
HN = {"hits": [
    {"title": "Show HN: Coffee order-ahead app for cafes", "url": "https://example.com/order-ahead", "objectID": "1",
     "created_at": "2025-03-01T00:00:00Z"},
    {"title": "Ask HN: Running a coffee shop?", "url": None, "objectID": "2", "created_at": "2024-01-01T00:00:00Z"},
]}


def _router(calls: list[str], wiki=WIKI, hn=HN):
    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "en.wikipedia.org":
            return httpx.Response(200, json=wiki)
        if request.url.host == "hn.algolia.com":
            return httpx.Response(200, json=hn)
        return httpx.Response(404)
    return httpx.MockTransport(handle)


def test_keywords_keep_only_meaningful_words():
    assert keywords("coffee shop online ordering app market size demand growth trends") [:3] == [
        "coffee", "shop", "ordering"]
    assert "the" not in keywords("the best way to build a website")


def test_open_web_mixes_wikipedia_and_hacker_news_and_caches(db_session):
    calls: list[str] = []
    provider = OpenWebProvider(transport=_router(calls))
    hits = provider.search(db_session, "coffee pickup ordering", max_results=4, category="business")
    assert [h.origin for h in hits] == ["wikipedia", "hackernews", "wikipedia", "hackernews"]
    assert hits[0].url == "https://en.wikipedia.org/wiki/Specialty_coffee"
    assert hits[0].snippet.startswith("Coffee roasted")  # HTML stripped
    assert hits[3].url == "https://news.ycombinator.com/item?id=2"  # Ask HN: the discussion itself
    assert all("NFU" not in h.title for h in hits)  # off-topic: shares no subject word
    n = len(calls)
    again = provider.search(db_session, "coffee pickup ordering", max_results=4, category="business")
    assert len(calls) == n and {h.origin for h in again} == {"cache"}


def test_open_web_outage_falls_back_to_seed_urls(db_session):
    provider = OpenWebProvider(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    hits = provider.search(db_session, "anything at all here", max_results=3, category="business")
    assert hits and {h.origin for h in hits} == {"seed"}


def test_without_a_tavily_key_discovery_is_keyless(monkeypatch):
    from app.config import get_settings
    from app.services.research.discovery import get_search_provider

    monkeypatch.setattr(get_settings(), "tavily_api_key", None)
    assert isinstance(get_search_provider(), OpenWebProvider)


def test_local_places_from_openstreetmap(db_session, monkeypatch):
    monkeypatch.setattr(openweb.time, "sleep", lambda s: None)
    sent: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(request.url.host)
        if request.url.host == "nominatim.openstreetmap.org":
            return httpx.Response(200, json=[{"osm_type": "relation", "osm_id": 7, "boundingbox": ["1", "2", "3", "4"]}])
        from urllib.parse import unquote_plus

        body = unquote_plus(request.content.decode())
        assert "(1.0,3.0,2.0,4.0)" in body and "coworking_space" in body
        return httpx.Response(200, json={"elements": [
            {"type": "node", "id": 1, "tags": {"name": "Plan9 Incubator", "website": "https://plan9.example",
                                               "addr:street": "Main Blvd", "addr:city": "Lahore"}},
            {"type": "way", "id": 2, "tags": {"amenity": "coworking_space", "name": "Desk Hub"}},
            {"type": "node", "id": 3, "tags": {"amenity": "coworking_space"}},  # unnamed: skipped
        ]})

    places = local_places(db_session, "Lahore, Pakistan", transport=httpx.MockTransport(handle))
    assert [p["name"] for p in places] == ["Plan9 Incubator", "Desk Hub"]
    assert places[0]["kind"] == "incubator" and places[1]["kind"] == "workspace"
    assert places[1]["osm_url"] == "https://www.openstreetmap.org/way/2"
    # cached: a second plan for the same place makes no calls
    n = len(sent)
    assert local_places(db_session, "Lahore, Pakistan", transport=httpx.MockTransport(handle)) == places
    assert len(sent) == n


def test_local_places_without_a_place_or_service_is_empty(db_session):
    assert local_places(db_session, "") == []
    assert local_places(db_session, "Nowhere", transport=httpx.MockTransport(lambda r: httpx.Response(503))) == []
