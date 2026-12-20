"""Crawler-to-index extraction: layout-preserving Markdown and the deterministic pre-filter."""

from __future__ import annotations

from app.services.knowledge.loaders import html_to_markdown, html_to_text, unlink_markdown
from app.services.knowledge.text import chunk_text
from app.services.scrapers.adapters import WikipediaAdapter
from app.services.scrapers.quality import check_quality

PAGE = """<html><head><title>Plan9 Incubator</title></head><body>
<nav><a href='/'>Home</a><a href='/about'>About</a></nav>
<article><h1>Plan9 Incubator</h1>
<p>Plan9 is a technology incubator run by the Punjab Information Technology Board. It supports
early-stage founders with free office space, mentoring and investor access for six months.</p>
<h2>Contact</h2>
<p>Address: 5th Floor, Arfa Software Technology Park, 346-B Ferozepur Road, Lahore. Read the
<a href='https://plan9.pitb.gov.pk/apply?utm_source=x'>application guide</a>.</p>
<table><tr><th>Programme</th><th>Duration</th><th>Seats</th></tr>
<tr><td>Launchpad</td><td>6 months</td><td>20</td></tr>
<tr><td>Scale</td><td>3 months</td><td>10</td></tr></table>
<p>Applications open every spring and autumn, and selected teams join a cohort of about twenty
startups that share the floor with mentors from local companies.</p></article>
<footer>All rights reserved</footer></body></html>"""


def test_markdown_keeps_headings_tables_and_address():
    loaded = html_to_text(PAGE, "https://plan9.pitb.gov.pk/")
    assert loaded is not None
    assert loaded.title == "Plan9 Incubator"
    text = loaded.text
    assert "## Contact" in text
    assert "346-B Ferozepur Road, Lahore" in text
    # the table keeps its rows and cell order
    assert "| Launchpad | 6 months | 20 |" in text
    assert "| Scale | 3 months | 10 |" in text
    # navigation and footer boilerplate are gone
    assert "Home" not in text and "All rights reserved" not in text


def test_links_are_kept_apart_from_the_text():
    loaded = html_to_text(PAGE, "https://plan9.pitb.gov.pk/")
    assert loaded.links == ["https://plan9.pitb.gov.pk/apply?utm_source=x"]
    assert "application guide" in loaded.text and "](" not in loaded.text
    assert 0 < loaded.link_density < 0.1


def test_unlink_markdown_drops_images_and_measures_density():
    text, links, density = unlink_markdown("![logo](a.png) [one](https://a.example) two")
    assert text.strip() == "one two"
    assert links == ["https://a.example"]
    assert 0.4 < density < 0.6


def test_markdown_headings_become_chunk_headings():
    loaded = html_to_text(PAGE, "https://plan9.pitb.gov.pk/")
    chunks = chunk_text(loaded.text, size=300, overlap=40)
    assert {c.heading for c in chunks} >= {"Plan9 Incubator", "Contact"}


def test_fallback_when_no_main_content():
    # a bare list page trafilatura may not call "main content" still yields its text
    html = "<html><body><ul><li>Coworking desks from 15,000 PKR per month in Gulberg III</li></ul></body></html>"
    assert "15,000 PKR" in html_to_markdown(html, "https://x.example/")
    assert html_to_markdown("<html><body></body></html>") == ""


def test_thin_and_link_heavy_pages_are_rejected():
    menu = "<html><body><div>" + "".join(
        f"<p><a href='/p{i}'>Product category number {i}</a> new</p>" for i in range(60)) + "</div></body></html>"
    loaded = html_to_text(menu, "https://shop.example/")
    assert loaded is not None and loaded.link_density > 0.5
    reason = check_quality(loaded.text, raw_size=len(menu), min_words=50, link_density=loaded.link_density)
    assert reason and reason.startswith("mostly links")
    prose = " ".join(["The incubator offers desks and mentoring to founders in the city."] * 12)
    assert check_quality(prose, raw_size=5000, min_words=50, link_density=0.05) is None
    assert check_quality("Thin page with a few words.", raw_size=900, min_words=50).startswith("too short")


def test_wikipedia_tail_is_cut_for_markdown_headings():
    text = "# Startup\n\nBody text here.\n\n## See also\n\n- Other\n\n## References\n\n1. x"
    assert WikipediaAdapter().postprocess(text).strip() == "# Startup\n\nBody text here."
    plain = "Startup\n\nBody text here.\nSee also\nOther"
    assert WikipediaAdapter().postprocess(plain).strip() == "Startup\n\nBody text here."


def test_crawler_skips_exact_duplicate_pages_before_ingest(db_session, project, monkeypatch):
    from sqlalchemy import select

    from app.models.project import Project
    from app.models.scrape import CrawlPage
    from app.services.knowledge import ingest as ingest_module
    from app.services.scrapers import crawler as crawler_module
    from tests.test_research import FakeFetcher, FakeRobots, _crawler, _page

    project_row = db_session.get(Project, project["id"])
    # the same article mirrored on two domains: the shingle check is per domain, the hash is not
    pages = {"https://a.test/post": _page("Tutor market"), "https://mirror.test/post": _page("Tutor market")}
    calls = []
    real = ingest_module.ingest_document
    monkeypatch.setattr(crawler_module, "ingest_document", lambda *a, **k: calls.append(1) or real(*a, **k))
    crawler, job = _crawler(db_session, project_row, FakeRobots(), FakeFetcher(pages))
    stats = crawler.crawl([crawler_module.CrawlTarget(u) for u in pages])
    db_session.commit()
    assert stats.stored == 1 and stats.duplicates == 1
    assert len(calls) == 1  # the copy never reached ingest (no chunking, no embedding)
    rows = {p.url: p for p in db_session.scalars(select(CrawlPage).where(CrawlPage.job_id == job.id))}
    assert rows["https://mirror.test/post"].skip_reason == "duplicate content"
    assert rows["https://mirror.test/post"].content_hash == rows["https://a.test/post"].content_hash


# ------------------------------------------------------------------ grounding

from datetime import datetime, timezone  # noqa: E402

from pydantic import BaseModel  # noqa: E402

from app.services.knowledge.embeddings import chunk_header, embedding_input  # noqa: E402
from app.services.knowledge.grounding import (  # noqa: E402
    GroundedValue,
    canonical_url,
    dedupe_records,
    ground_fields,
    ground_model,
    merge_quotes,
    normalize_location,
    normalize_name,
    normalize_phone,
    verify_quote,
)

SOURCE = html_to_text(PAGE, "https://plan9.pitb.gov.pk/").text


def test_verbatim_and_lightly_reformatted_quotes_pass():
    assert verify_quote("Plan9 is a technology incubator run by the Punjab Information Technology Board", SOURCE).verified
    # curly quotes, case, line breaks and table pipes do not matter
    assert verify_quote("ADDRESS:  5th Floor,\nArfa Software Technology Park", SOURCE).score == 100
    assert verify_quote("Launchpad 6 months 20", SOURCE).verified
    # one typo in a long quote still matches
    assert verify_quote("It supports early-stage founders with free ofice space and mentoring", SOURCE).verified


def test_hallucinated_or_mismatched_quotes_are_rejected():
    assert not verify_quote("Plan9 charges 50,000 PKR per month for a private office", SOURCE).verified
    assert not verify_quote("Applications open every winter for international teams only", SOURCE).verified
    assert not verify_quote("Scale", "Launch") .verified  # short: exact only
    assert not verify_quote("", SOURCE).verified
    # a long invented quote that merely contains the (short) source is not a match
    assert not verify_quote("Plan9 Incubator offers free housing, stipends and a visa to every founder",
                            "Plan9 Incubator").verified


def test_missing_fields_abstain_to_null():
    record = ground_fields(
        {"name": "Plan9 Incubator", "address": "346-B Ferozepur Road, Lahore", "phone": None, "email": ""},
        {"name": "Plan9 Incubator", "address": "346-B Ferozepur Road, Lahore"},
        SOURCE,
    )
    assert record.fields == {"name": "Plan9 Incubator", "address": "346-B Ferozepur Road, Lahore",
                             "phone": None, "email": None}
    assert record.verified_count == 2 and not record.rejected


def test_ungrounded_critical_field_is_nulled_and_logged(caplog):
    record = ground_fields(
        {"name": "Plan9 Incubator", "address": "12 Mall Road, Lahore", "seats": "20"},
        {"name": "Plan9 Incubator", "address": "12 Mall Road, Lahore",
         # a real quote, but it does not say the extracted value
         "seats": "Address: 5th Floor, Arfa Software Technology Park"},
        SOURCE, critical=["address"], context="test",
    )
    assert record.fields["name"] == "Plan9 Incubator"
    assert record.fields["address"] is None and record.fields["seats"] is None
    assert set(record.rejected) == {"address", "seats"}
    warned = [r for r in caplog.records if getattr(r, "grounding", {}).get("field") == "address"]
    assert warned and warned[0].levelname == "WARNING" and warned[0].grounding["critical"] is True


def test_record_without_any_verified_field_is_dropped():
    assert ground_fields({"name": "Imaginary Hub"}, {"name": "Imaginary Hub"}, SOURCE) is None


def test_ground_model_for_llm_schemas():
    class Incubator(BaseModel):
        source_url: str
        name: GroundedValue
        address: GroundedValue
        phone: GroundedValue

    filled = Incubator(
        source_url="https://plan9.pitb.gov.pk/",
        name=GroundedValue(value="Plan9", evidence_quote="Plan9 is a technology incubator"),
        address=GroundedValue(value="346-B Ferozepur Road, Lahore", evidence_quote="346-B Ferozepur Road, Lahore"),
        phone=GroundedValue(value="+92 42 111 222 333", evidence_quote="Call +92 42 111 222 333"),
    )
    record = ground_model(filled, SOURCE)
    assert record.fields["source_url"] == "https://plan9.pitb.gov.pk/"
    assert record.fields["name"] == "Plan9" and record.fields["address"]
    assert record.fields["phone"] is None  # the number is not on the page


def test_normalisers():
    assert canonical_url("HTTPS://WWW.Plan9.pk:443/apply/?utm_source=x&b=2&a=1#top") == "https://plan9.pk/apply?a=1&b=2"
    assert canonical_url("www.plan9.pk/", keep_www=True) == "https://www.plan9.pk"
    assert normalize_phone("0092 42 111-222-333") == "+9242111222333"
    assert normalize_phone("+92 (42) 3577-1234; 0300 1234567") == "+924235771234"
    assert normalize_phone("(042) 3577 1234", "92") == "+924235771234"
    assert normalize_name("The Plan9 Incubator (Pvt) Ltd.") == "plan9 incubator"
    assert normalize_location(" 346-B  Ferozepur Road ,, Lahore,lahore ") == "346-B Ferozepur Road, Lahore"


def _rec(name, url, address, fields, quotes):
    return {"name": name, "url": url, "address": address, "fields": fields, "evidence": quotes}


def test_overlapping_records_from_several_pages_are_merged():
    records = [
        _rec("Plan9 Incubator", "https://plan9.pitb.gov.pk/?utm_source=a", "Arfa Tower, Lahore", 2,
             [{"url": "https://plan9.pitb.gov.pk/", "quote": "Plan9 is a technology incubator"}]),
        _rec("NIC Lahore", "https://niclahore.com", "LUMS, Lahore", 3, [{"url": "x", "quote": "NIC"}]),
        # same site and name as the first, read from another page: more verified fields
        _rec("plan9 incubator", "https://www.plan9.pitb.gov.pk", "", 4,
             [{"url": "https://plan9.pitb.gov.pk/about", "quote": "Applications open every spring"},
              {"url": "https://plan9.pitb.gov.pk", "quote": "plan9 is a technology  incubator"}]),
        # same name and address as the first, no website
        _rec("Plan9 Incubator", "", "Arfa Tower,  Lahore", 1,
             [{"url": "https://osm.org/node/1", "quote": "Plan9 Incubator"}]),
    ]

    def merge(kept, other):
        kept["evidence"] = merge_quotes(kept["evidence"], other["evidence"])

    out = dedupe_records(records, url=lambda r: r["url"], name=lambda r: r["name"], address=lambda r: r["address"],
                         score=lambda r: r["fields"], merge=merge)
    assert [r["name"] for r in out] == ["plan9 incubator", "NIC Lahore"]  # the best record, in first position
    quotes = [q["quote"] for q in out[0]["evidence"]]
    assert len(quotes) == 3  # the repeated quote from the same site is kept once
    assert "Applications open every spring" in quotes and "Plan9 Incubator" in quotes


def test_chain_branches_sharing_a_site_stay_apart():
    a = {"name": "Regus", "url": "https://regus.com", "address": "Gulberg, Lahore", "lat": 31.51}
    b = {"name": "Regus", "url": "https://regus.com", "address": "DHA, Lahore", "lat": 31.47}
    out = dedupe_records([a, b], url=lambda r: r["url"], name=lambda r: r["name"], address=lambda r: r["address"],
                         score=lambda r: 1, merge=lambda k, o: None,
                         same_url_ok=lambda x, y: abs(x["lat"] - y["lat"]) < 0.003)
    assert len(out) == 2


def test_places_listings_are_normalised_and_deduplicated():
    from app.schemas.places import Listing, Proof
    from app.services.places.ecosystem import tidy_listings

    now = datetime.now(timezone.utc)

    def listing(id_, website, phone, proof_url, snippet, lat=31.4700):
        return Listing(id=id_, name="Daftarkhwan One", category="coworking", kind="Coworking space", lat=lat,
                       lon=74.4000, distance_m=0, address="Sector  XX,  DHA Phase 3 , Lahore", address_source="listed",
                       phone=phone, website=website,
                       proofs=[Proof(source="openstreetmap", url=proof_url, snippet=snippet, checked_at=now)])

    out = tidy_listings([
        listing("a", "https://www.daftarkhwan.com/?utm_campaign=map", "", "https://osm.org/node/1", "Daftarkhwan One"),
        listing("b", "https://www.daftarkhwan.com/", "0092 42 111 323 926", "https://www.wikidata.org/Q1",
                "Daftarkhwan One, coworking"),
        listing("c", "https://www.daftarkhwan.com", "", "https://osm.org/node/9", "Daftarkhwan One", lat=31.5200),
    ])
    assert len(out) == 1  # same name and address: one place, even the far mapped point
    kept = out[0]
    assert kept.website == "https://www.daftarkhwan.com" and kept.phone == "+9242111323926"
    assert kept.address == "Sector XX, DHA Phase 3, Lahore"
    assert {p.url for p in kept.proofs} == {"https://osm.org/node/1", "https://www.wikidata.org/Q1",
                                            "https://osm.org/node/9"}


# ------------------------------------------------------------------ metadata header


def test_chunk_header_and_embedding_input():
    header = chunk_header(category="business", location="Lahore", entity="Plan9 Incubator",
                          url="https://www.plan9.pitb.gov.pk/apply")
    assert header == "[Category: business | Location: Lahore | Entity: Plan9 Incubator | Source: plan9.pitb.gov.pk]"
    assert chunk_header(category="software") == "[Category: software]"
    assert chunk_header() == ""
    assert embedding_input("T", "body", header).startswith(header + " T. body")
    assert embedding_input("T", "body") == "T. body"  # no header: the text the stored vectors were built from


def test_ingest_stores_provenance_columns(db_session, monkeypatch):
    from app.models.research import ResearchSource
    from app.services.knowledge.ingest import DocumentIn, ingest_document, source_header

    result = ingest_document(db_session, DocumentIn(
        title="Plan9 Incubator", text=SOURCE, kb="A", url="https://plan9.pitb.gov.pk/", category="business",
        location="Lahore", licence_note="test", attribution="test"), min_words=20)
    assert result.status == "created"
    source = db_session.get(ResearchSource, result.source_id)
    assert source.location == "Lahore" and source.verified is False and source.evidence_quotes == []
    assert source.content_hash and source.url == "https://plan9.pitb.gov.pk/"
    from app.config import get_settings

    assert source_header(source) == ""  # off by default (EMBEDDING_CHUNK_HEADER)
    monkeypatch.setattr(get_settings(), "embedding_chunk_header", True)
    assert source_header(source) == ("[Category: business | Location: Lahore | Entity: Plan9 Incubator | "
                                     "Source: plan9.pitb.gov.pk]")
