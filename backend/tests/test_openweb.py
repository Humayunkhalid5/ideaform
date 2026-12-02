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


def test_nothing_on_topic_adds_no_generic_pages(db_session):
    calls: list[str] = []
    off_topic = {"query": {"search": [{"title": "NFU Mutual", "snippet": "insurance"}]}}
    provider = OpenWebProvider(transport=_router(calls, wiki=off_topic, hn={"hits": []}))
    assert provider.search(db_session, "barber shop booking", max_results=4, category="business") == []


def test_open_web_outage_falls_back_to_seed_urls(db_session):
    provider = OpenWebProvider(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    hits = provider.search(db_session, "anything at all here", max_results=3, category="business")
    assert hits and {h.origin for h in hits} == {"seed"}


def test_discovery_needs_no_key(monkeypatch):
    from app.services.research.discovery import get_search_provider

    assert isinstance(get_search_provider(), OpenWebProvider)


GITHUB = {"items": [
    {"full_name": "acme/coffee-order", "html_url": "https://github.com/acme/coffee-order",
     "description": "Open-source coffee ordering app for cafes", "stargazers_count": 120,
     "topics": ["coffee", "ordering"], "pushed_at": "2026-10-01T00:00:00Z", "homepage": "https://acme.example"},
    {"full_name": "someone/script", "html_url": "https://github.com/someone/script",
     "description": "According to all known laws of aviation " * 20 + "coffee ordering", "stargazers_count": 50},
    {"full_name": "x/insurance", "html_url": "https://github.com/x/insurance",
     "description": "Insurance quotes", "stargazers_count": 90},
]}
ARXIV = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><id>http://arxiv.org/abs/2401.00001v2</id><title>Mobile coffee ordering and
 queue times</title><summary>We study coffee ordering apps and queues.</summary>
<published>2024-01-01T00:00:00Z</published></entry>
<entry><id>http://arxiv.org/abs/2401.00002v1</id><title>Galaxy rotation</title><summary>Stars.</summary></entry>
</feed>"""


def test_github_and_arxiv_sources_keep_only_on_topic_results():
    from app.services.research import sources

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.github.com":
            assert "coffee ordering" in request.url.params["q"]
            return httpx.Response(200, json=GITHUB)
        if request.url.host == "export.arxiv.org":
            return httpx.Response(200, content=ARXIV)
        return httpx.Response(404)

    with sources.make_client(httpx.MockTransport(handle)) as client:
        repos = sources.github(client, ["coffee", "ordering"], 5)
        papers = sources.arxiv(client, ["coffee", "ordering"], 5)
    assert [r.url for r in repos] == ["https://github.com/acme/coffee-order"]  # pasted text and off-topic dropped
    assert "120 stars" in repos[0].snippet and repos[0].origin == "github"
    assert [p.url for p in papers] == ["https://arxiv.org/abs/2401.00001"]  # https, no version suffix


def test_a_busy_api_is_left_alone_for_the_rest_of_the_run():
    from app.services.research import sources

    calls: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        return httpx.Response(429, headers={"Retry-After": "120"})

    with sources.make_client(httpx.MockTransport(handle)) as client:
        assert sources.run_source("github", client, ["coffee"], 3) == ([], False)
        assert sources.run_source("github", client, ["coffee"], 3) == ([], False)
    assert calls == ["api.github.com"]  # the second search did not call out


def test_official_website_from_wikidata(db_session):
    calls: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.params["action"])
        if request.url.params["action"] == "wbsearchentities":
            return httpx.Response(200, json={"search": [{"id": "Q1", "label": "Shopify"},
                                                        {"id": "Q2", "label": "Shopify Plus"}]})
        assert request.url.params["entity"] == "Q1"
        return httpx.Response(200, json={"claims": {"P856": [
            {"mainsnak": {"datavalue": {"value": "https://www.shopify.com"}}}]}})

    provider = OpenWebProvider(transport=httpx.MockTransport(handle))
    assert provider.official_website(db_session, "Shopify") == ("https://www.shopify.com",
                                                                "https://www.wikidata.org/wiki/Q1")
    assert provider.official_website(db_session, "Shopify") == ("https://www.shopify.com",
                                                                "https://www.wikidata.org/wiki/Q1")
    assert calls == ["wbsearchentities", "wbgetclaims"]  # the second lookup came from the cache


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


# ---------------------------------------------------------------- SSRF guard and security headers


def test_crawler_never_fetches_internal_addresses():
    from app.services.scrapers.fetcher import fetch
    from app.services.scrapers.netguard import blocked_reason

    for url in ("http://localhost:8000/projects", "http://127.0.0.1:5434/", "http://169.254.169.254/latest/meta-data",
                "http://10.0.0.5/admin", "http://[::1]/", "file:///etc/passwd", "http://user:pw@example.com/",
                "http://example.com:5432/", "http://192.168.1.1/", "http://metadata.google.internal/",
                "http://[::ffff:127.0.0.1]/"):
        assert blocked_reason(url), url
    assert blocked_reason("https://en.wikipedia.org/wiki/Coffee") is None
    assert blocked_reason("https://unresolvable-host.invalid/page") is None  # fails on its own
    result = fetch("http://127.0.0.1:8000/auth/me")
    assert not result.ok and result.error.startswith("blocked:")


def test_a_redirect_to_an_internal_address_is_refused():
    from app.services.scrapers.fetcher import fetch
    from app.services.scrapers.netguard import check_request

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.host == "public.test":
            return httpx.Response(302, headers={"Location": "http://127.0.0.1:5434/"})
        return httpx.Response(200, text="internal secrets")

    client = httpx.Client(transport=httpx.MockTransport(handle), follow_redirects=True,
                          event_hooks={"request": [check_request]})
    result = fetch("http://public.test/start", client=client, attempts=1)
    assert not result.ok and "blocked" in (result.error or "") and b"secrets" not in result.body


def test_api_responses_carry_security_headers(client):
    r = client.get("/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert "default-src 'none'" in r.headers["content-security-policy"]
