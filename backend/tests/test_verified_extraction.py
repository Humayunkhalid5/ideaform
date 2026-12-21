"""Verified fact extraction: clean Markdown, strict schema, null abstention, the rapidfuzz gate,
fingerprint deduplication and ingestion into the RAG tables."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app.models.research import Embedding, ResearchChunk, ResearchSource
from app.services.knowledge.ingest import DocumentIn, ingest_document
from app.services.knowledge.loaders import html_to_text
from app.services.llm.base import LLMProvider, LLMResult, LLMTier
from app.services.nlp import verified_extraction as vx
from app.services.nlp.verified_extraction import (
    ClaimList,
    ExtractedClaim,
    extract_verified_facts,
    fingerprint,
    ingest_verified_extraction_to_rag,
    normalize_date,
    normalize_value,
    verify_extraction,
)

URL = "https://tutorhub.test/pricing"
FACTS = (
    "TutorHub charges a 15% commission on every lesson booked through the app. "
    "The platform lists 12,000 registered tutors in Lahore and Karachi. "
    "Premium membership costs Rs. 1,500 per month for students. "
    "TutorHub was founded in March 2021 by two LUMS graduates."
)
FILLER = " ".join(
    f"Paragraph {i}: university students compare affordable tutors, read verified reviews and book "
    "sessions; tutoring marketplaces charge tutors a commission on each lesson."
    for i in range(8)
)

NOISY = f"""<html><head><title>TutorHub pricing</title><script>var x = 1;</script>
<style>.a{{color:red}}</style></head><body>
<nav><a href="/">Home</a> | <a href="/login">Log in</a></nav>
<div class="cookie-banner">We use cookies. Accept cookies</div>
<main><article><h1>TutorHub pricing</h1>
<p>{FACTS}</p>
<h2>What you get</h2>
<ul><li>Verified tutor profiles</li><li>In-app <b>scheduling</b> and reminders</li></ul>
<table><tr><th>Plan</th><th>Price</th></tr><tr><td>Basic</td><td>Free</td></tr>
<tr><td>Premium</td><td>Rs. 1,500 / month</td></tr></table>
<p>{FILLER}</p></article></main>
<aside>Ad: buy shoes</aside><footer>All rights reserved 2024</footer></body></html>"""


def claim(**kw) -> ExtractedClaim:
    base = dict(entity="TutorHub", category="pricing", field_name="commission", value="15%",
                evidence_quote="TutorHub charges a 15% commission on every lesson", source_url=URL, confidence=0.9)
    base.update(kw)
    return ExtractedClaim(**base)


# ------------------------------------------------------------------ 1. cleaning


def test_noisy_html_becomes_clean_markdown():
    loaded = html_to_text(NOISY, URL)
    text = loaded.text
    assert "# TutorHub pricing" in text and "## What you get" in text
    assert "- Verified tutor profiles" in text  # the list survives as a list
    assert "**scheduling**" in text  # include_formatting keeps emphasis
    assert "| Premium | Rs. 1,500 / month |" in text  # the table keeps its rows
    for junk in ("var x", "color:red", "Log in", "buy shoes", "All rights reserved"):
        assert junk not in text


def test_adapter_attaches_source_metadata():
    from app.services.scrapers.adapters import select as select_adapter

    extracted = select_adapter(URL).extract(URL, NOISY.encode(), "text/html")
    meta = extracted.metadata
    assert meta["source_url"] == URL and meta["domain"] == "tutorhub.test" and meta["source_type"] == "web"
    assert meta["fetched_at"] and meta["content_hash"] is None  # the crawler sets the hash after cleaning


# ------------------------------------------------------------------ 2. schema and abstention


def test_schema_is_strict():
    with pytest.raises(ValidationError):
        ClaimList.model_validate({"claims": [{"field_name": "price", "confidence": 0.9, "guess": "yes"}]})
    with pytest.raises(ValidationError):
        claim(confidence=1.7)
    assert claim(field_name="Monthly Fee").field_name == "monthly_fee"
    assert claim(category="Organization").category == "organisation"


def test_missing_values_abstain_and_are_not_stored():
    kept, rejected = verify_extraction(
        [claim(field_name="founded_by_name", value=None, evidence_quote=None),  # abstained: fine
         claim(field_name="revenue", value="", evidence_quote="TutorHub charges"),
         claim(field_name="users", value="12,000", evidence_quote=None)],  # a value with no quote
        FACTS, URL, fallback_entity="TutorHub pricing")
    assert kept == []
    assert [r.reason for r in rejected] == ["no evidence quote"]


# ------------------------------------------------------------------ 3. the rapidfuzz gate


def test_verbatim_claims_pass_and_are_normalised():
    kept, rejected = verify_extraction([
        claim(),
        claim(field_name="registered_tutors", category="metric", value=12000, unit=None,
              evidence_quote="The platform lists 12,000 registered tutors in Lahore and Karachi."),
        claim(field_name="monthly_fee", value="Rs. 1,500", unit="Rs.",
              evidence_quote="Premium membership costs Rs. 1,500 per month for students."),
        claim(field_name="founded", category="organisation", value="March 2021",
              evidence_quote="TutorHub was founded in March 2021 by two LUMS graduates.", source_url="https://evil.test"),
    ], FACTS, URL, fallback_entity="TutorHub pricing")
    assert not rejected
    got = {c.field_name: (c.value, c.unit) for c in kept}
    assert got == {"commission": ("15", "%"), "registered_tutors": ("12000", None),
                   "monthly_fee": ("1500", "PKR"), "founded": ("2021-03", None)}
    assert all(c.source_url == URL and c.score >= 88 for c in kept)  # provenance is the page, not the model
    assert kept[2].chunk_text("business").startswith(
        f"[Entity: TutorHub | Category: business | Source: {URL}] Fact: monthly fee: 1500 PKR. Evidence: \"")


def test_fabricated_or_mismatched_claims_are_rejected():
    kept, rejected = verify_extraction([
        # the quote is invented
        claim(field_name="refund_days", value="7", evidence_quote="Students get a full refund within 7 days"),
        # a real quote, but a different number
        claim(value="20%", evidence_quote="TutorHub charges a 15% commission on every lesson"),
        # a real quote that does not state the value at all
        claim(field_name="city", category="location", value="Islamabad",
              evidence_quote="The platform lists 12,000 registered tutors in Lahore and Karachi."),
        # unsure model
        claim(confidence=0.2),
    ], FACTS, URL, fallback_entity="TutorHub pricing")
    assert kept == []
    assert [r.reason for r in rejected][:3] == [
        "quote not found in the source", "the quote does not state the value", "the quote does not state the value"]
    assert rejected[3].reason.startswith("confidence")


def test_unknown_entity_falls_back_to_the_page_and_unit_must_be_written():
    kept, _ = verify_extraction(
        [claim(entity="Acme Learning Corp", unit="USD")], FACTS, URL, fallback_entity="TutorHub pricing")
    assert kept[0].entity == "TutorHub pricing"  # the model's entity is not on the page
    assert kept[0].unit == "%"  # "USD" is not in the quote; the % sign is


def test_normalisers():
    assert normalize_value("$1.2 million") == ("1200000", "USD")
    assert normalize_value("PKR 25,000") == ("25000", "PKR")
    assert normalize_value("500 sq ft") == ("500", "sq_ft")
    assert normalize_value(15000, "Rs") == ("15000", "PKR")
    assert normalize_value("  Gulberg   III ") == ("Gulberg III", None)
    assert normalize_date("12th March, 2024") == "2024-03-12"
    assert normalize_date("Sept 3, 2023") == "2023-09-03"
    assert normalize_date("2023-02-30") is None and normalize_date("Lahore") is None
    assert fingerprint("TutorHub (Pvt) Ltd", "fee", "1500", "https://www.tutorhub.test/?utm_source=x") == \
        fingerprint("tutorhub", "fee", "1500", "https://tutorhub.test")


# ------------------------------------------------------------------ 4. ingestion and deduplication


def _source(db, project_row) -> ResearchSource:
    result = ingest_document(db, DocumentIn(
        title="TutorHub pricing", text=html_to_text(NOISY, URL).text, kb="C", url=URL, source_type="web",
        category="business", user_id=project_row.user_id, project_id=project_row.id,
        licence_note="test", attribution="test"))
    assert result.status == "created"
    return db.get(ResearchSource, result.source_id)


@pytest.fixture
def project_row(db_session, project):
    from app.models.project import Project

    return db_session.get(Project, project["id"])


def _counts(db, source_id):
    chunks = db.scalar(select(func.count()).select_from(ResearchChunk).where(ResearchChunk.source_id == source_id))
    vectors = db.scalar(select(func.count()).select_from(Embedding).join(ResearchChunk)
                        .where(ResearchChunk.source_id == source_id))
    return chunks, vectors


def test_verified_claims_are_ingested_once(db_session, project_row):
    source = _source(db_session, project_row)
    page_chunks, page_vectors = _counts(db_session, source.id)
    kept, _ = verify_extraction([claim(), claim(field_name="founded", category="organisation", value="March 2021",
                                               evidence_quote="TutorHub was founded in March 2021")],
                                FACTS, URL, fallback_entity=source.title)
    first = ingest_verified_extraction_to_rag(db_session, source, kept)
    db_session.commit()
    assert first.inserted == 2 and first.duplicates == 0
    assert _counts(db_session, source.id) == (page_chunks + 2, page_vectors + 2)

    rows = db_session.scalars(select(ResearchChunk).where(ResearchChunk.id.in_(first.chunk_ids))).all()
    assert all(r.kb == "C" and r.project_id == project_row.id and r.user_id == project_row.user_id for r in rows)
    assert all(r.content.startswith("[Entity: TutorHub | Category: business") for r in rows)
    db_session.refresh(source)
    facts = [e for e in source.evidence_quotes if e.get("kind") == "fact"]
    assert source.verified and len(facts) == 2 and all(len(e["fingerprint"]) == 64 for e in facts)

    # the same extraction again (a repeated run): nothing new
    again, _ = verify_extraction([claim(entity="TutorHub ", evidence_quote=" TutorHub charges a 15% commission on every lesson ")],
                                 FACTS, URL, fallback_entity=source.title)
    second = ingest_verified_extraction_to_rag(db_session, source, again)
    db_session.commit()
    assert second.inserted == 0 and second.duplicates == 1
    assert _counts(db_session, source.id) == (page_chunks + 2, page_vectors + 2)


# ------------------------------------------------------------------ the two model stages


class FactsLLM(LLMProvider):
    """FAST picks the passage with the facts; STRONG returns real, invented and empty claims."""

    name, fast_model, strong_model = "fake", "fake-fast", "fake-strong"

    def __init__(self, claims=None, broken=False):
        self.calls: list[LLMTier] = []
        self.claims = claims
        self.broken = broken

    def health(self):
        return True, "ok"

    def complete(self, messages, *, tier=LLMTier.STRONG, **kw) -> LLMResult:
        self.calls.append(tier)
        prompt = messages[1].content if len(messages) > 1 else ""
        if tier == LLMTier.FAST:
            ids = [line.split("]")[0].strip("[") for line in prompt.splitlines()
                   if line.startswith("[P") and "commission on every lesson booked" in line]
            body = {"passages": ids or ["P1"]}
        elif self.broken:
            return LLMResult(text='{"claims": [{"field_name": "x"}]}', model="fake-strong")  # never valid
        else:
            body = {"claims": self.claims if self.claims is not None else [
                {"entity": "TutorHub", "category": "pricing", "field_name": "commission", "value": "15%",
                 "unit": "%", "evidence_quote": "TutorHub charges a 15% commission on every lesson booked through the app.",
                 "source_url": URL, "confidence": 0.95},
                {"entity": "TutorHub", "category": "metric", "field_name": "registered_tutors", "value": 12000,
                 "unit": None, "evidence_quote": "The platform lists 12,000 registered tutors in Lahore and Karachi.",
                 "source_url": URL, "confidence": 0.9},
                {"entity": "TutorHub", "category": "funding", "field_name": "funding_raised", "value": "$2 million",
                 "unit": "USD", "evidence_quote": "TutorHub raised $2 million from Sequoia in 2023.",
                 "source_url": URL, "confidence": 0.8},  # hallucinated
                {"entity": "TutorHub", "category": "organisation", "field_name": "ceo", "value": None,
                 "unit": None, "evidence_quote": None, "source_url": URL, "confidence": 0.1},  # abstained
            ]}
        return LLMResult(text=json.dumps(body), model="fake", tokens_in=10, tokens_out=10)


def test_two_stage_extraction_uses_fast_then_strong(db_session, project_row):
    source = _source(db_session, project_row)
    llm = FactsLLM()
    summary = extract_verified_facts(db_session, [source.id], project_brief="Tutor marketplace", provider=llm)
    db_session.commit()
    assert llm.calls == [LLMTier.FAST, LLMTier.STRONG]
    assert summary.as_dict() == {"pages": 1, "claims": 4, "verified": 2, "rejected": 1, "inserted": 2,
                                 "duplicates": 0, "failed_pages": 0}
    contents = [e["field"] for e in db_session.get(ResearchSource, source.id).evidence_quotes if e.get("kind") == "fact"]
    assert contents == ["commission", "registered_tutors"]
    # fact chunks are never read back as passages for another extraction
    assert all(not c.content.startswith(vx.FACT_PREFIX) for c in vx._passages(db_session, source))
    again = extract_verified_facts(db_session, [source.id], project_brief="Tutor marketplace", provider=FactsLLM())
    assert again.inserted == 0 and again.duplicates == 2


def test_invalid_output_is_retried_once_then_dropped(db_session, project_row):
    source = _source(db_session, project_row)
    before = _counts(db_session, source.id)
    llm = FactsLLM(broken=True)
    summary = extract_verified_facts(db_session, [source.id], project_brief="Tutor marketplace", provider=llm)
    assert llm.calls == [LLMTier.FAST, LLMTier.STRONG, LLMTier.STRONG]  # one repair with the error, no more
    assert summary.failed_pages == 1 and summary.inserted == 0
    assert _counts(db_session, source.id) == before


def test_no_llm_key_means_no_extraction(db_session, project_row):
    source = _source(db_session, project_row)
    assert extract_verified_facts(db_session, [source.id], project_brief="x").pages == 0


# ------------------------------------------------------------------ 5. end to end through a research run


def test_research_run_adds_verified_facts_to_the_rag_tables(client, auth, project, fake_llm, monkeypatch,
                                                            db_session):
    from app.services.research import agent
    from app.services.scrapers.crawler import Crawler
    from tests.test_research import FakeFetcher, FakeProvider, FakeRobots

    pid = project["id"]
    client.post(f"/projects/{pid}/understand", headers=auth)
    fetcher = FakeFetcher({URL: NOISY})
    monkeypatch.setattr(agent, "get_search_provider", lambda: FakeProvider([URL]))
    monkeypatch.setattr(vx, "llm_available", lambda: True)
    monkeypatch.setattr(vx, "get_llm", lambda: FactsLLM())
    real = agent.run_research
    monkeypatch.setattr(agent, "run_research", lambda *a, **k: real(
        *a, crawler_factory=lambda *x, **y: Crawler(*x, robots=FakeRobots(), fetcher=fetcher, **y), **k))

    r = client.post(f"/projects/{pid}/research", json={"queries": ["tutoring marketplace commission"]}, headers=auth)
    assert r.status_code == 202, r.text  # JOBS_INLINE: the run has finished here
    run = client.get(f"/runs/{r.json()['run_id']}", headers=auth).json()
    assert run["status"] == "succeeded"

    db_session.expire_all()
    facts = db_session.scalars(select(ResearchChunk).where(ResearchChunk.project_id == pid)
                               .where(ResearchChunk.content.startswith(vx.FACT_PREFIX))).all()
    assert len(facts) == 2 and all(f.embedding is not None for f in facts)

    # the unchanged search endpoint finds them, with the page as citation
    hits = client.post(f"/projects/{pid}/search", json={"query": "TutorHub commission per lesson"},
                       headers=auth).json()["passages"]
    fact_hits = [h for h in hits if h["content"].startswith(vx.FACT_PREFIX)]
    assert fact_hits and all(h["url"] == URL and h["kb"] == "C" for h in fact_hits)
    assert any("Fact: commission: 15 %" in h["content"] for h in fact_hits)
    summary = run["output_ref"]["verified_facts"] if run.get("output_ref") else None
    assert summary is None or summary["inserted"] == 2
