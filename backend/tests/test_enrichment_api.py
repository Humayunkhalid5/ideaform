"""Knowledge enrichment: expansion -> retrieval -> rerank -> verified extraction.

The LLM is faked (as everywhere in the suite); retrieval, the de-duplication, the quote
check and the anti-hallucination rules are the real code.
"""

from __future__ import annotations

import json
import uuid

from sqlalchemy import select

from app.models.user import User
from app.services.knowledge.ingest import DocumentIn, ingest_document
from app.services.llm.base import LLMResult

TEXT = (
    "Salon and barber shop booking software helps owners fill empty chairs. Customers book "
    "an appointment online, choose a stylist and pay a deposit at booking, which cuts "
    "no-shows sharply. The software sends a reminder text message before the appointment "
    "and lets the shop sell retail products at the counter. Most tools charge a monthly "
    "subscription per chair, with a card payment fee on each deposit. Owners also use the "
    "customer history to run a loyalty offer and to bring back clients who stopped coming."
)

QUOTE = "Customers book an appointment online, choose a stylist and pay a deposit at booking"

SUB_QUERIES = [
    "barber shop booking app",
    "salon appointment scheduling software",
    "queue management tools for shops",
    "deposit pricing and payment fees",
    "customer retention loyalty offers",
]


class FakeEnrichmentProvider:
    """Answers the two schemas the enrichment asks for."""

    name = "fake"
    fast_model = "fake-fast"
    strong_model = "fake-strong"

    def __init__(self) -> None:
        self.calls: list[str] = []

    def health(self):
        return True, "ok"

    def complete(self, messages, *, tier=None, temperature=None, max_tokens=None,
                 json_mode=False, reasoning_effort=None) -> LLMResult:
        hint = messages[-1].content
        if '"title":"QueryExpansion"' in hint:
            name = "QueryExpansion"
            body = {"core_intent": "Open a barber shop that takes online bookings and deposits",
                    "sub_queries": SUB_QUERIES,
                    "hyde_passage": "Barber shops sell appointment slots. Booking software "
                                    "records the deposit and reminds the customer."}
        else:
            name = "EnrichmentResult"
            body = {
                "verified_references": [
                    {"ref_id": "R1", "quote": QUOTE, "note": "deposits cut no-shows"},
                    # a reference the retrieval never returned: must be dropped
                    {"ref_id": "R9", "quote": "Revenue grows forty percent a year.", "note": "invented"},
                    # a real reference with a quote that is not in the passage: must be dropped
                    {"ref_id": "R1", "quote": "Barber shops must register with the city.", "note": "invented"},
                ],
                "extracted_insights": [
                    {"insight": "A deposit at booking reduces no-shows.", "ref_ids": ["R1", "R9"],
                     "requirement": "Take a deposit when the customer books", "cross_domain": True},
                    {"insight": "Reminder texts bring customers back.", "ref_ids": ["R7"]},
                ],
                "project_improvements": [
                    {"title": "Charge a small deposit", "change": "Ask for a deposit at booking.",
                     "ref_ids": ["R1"], "dimension": "business model",
                     "requirements": ["The app takes a deposit at booking."]},
                    {"title": "Unsupported change", "change": "Buy a fleet of vans.",
                     "ref_ids": ["R9"]},
                ],
                "missing_data": ["Payment processor fees", "Local licensing rules"],
            }
        self.calls.append(name)
        return LLMResult(text=json.dumps(body), model=self.strong_model, tokens_in=10, tokens_out=20)


def _seed_document(db_session, project_json: dict) -> uuid.UUID:
    user = db_session.scalar(select(User).where(User.email == "alice@example.com"))
    result = ingest_document(
        db_session,
        DocumentIn(
            title="Salon booking benchmarks",
            text=TEXT,
            kb="C",
            url="https://example.test/salon-booking",
            source_type="web",
            publisher="Example Research",
            attribution="Example Research, retrieved today",
            category="business",
            adapter="upload",
            user_id=user.id,
            project_id=uuid.UUID(project_json["id"]),
        ),
        min_words=20,
    )
    assert result.status == "created", result.reason
    db_session.commit()
    return result.source_id


def test_enrichment_returns_only_verified_references(client, auth, project, db_session, monkeypatch):
    _seed_document(db_session, project)
    fake = FakeEnrichmentProvider()
    monkeypatch.setattr("app.services.nlp.enrichment.get_llm", lambda: fake)

    response = client.post(f"/projects/{project['id']}/enrichment", headers=auth)
    assert response.status_code == 200, response.text
    body = response.json()

    # the prompt was widened into five angles plus the hypothetical passage, with its intent
    assert body["core_intent"] == "Open a barber shop that takes online bookings and deposits"
    assert body["sub_queries"] == SUB_QUERIES
    assert body["hyde_passage"].startswith("Barber shops sell appointment slots.")

    # only the reference whose quote is really in the retrieved passage survives
    assert len(body["verified_references"]) == 1
    reference = body["verified_references"][0]
    assert reference["ref_id"] == "R1"
    assert reference["quote"] == QUOTE
    assert reference["title"] == "Salon booking benchmarks"
    assert reference["url"] == "https://example.test/salon-booking"
    assert reference["section"] == "chunk 1"
    assert reference["kb"] == "C"

    dropped = " | ".join(body["dropped"])
    assert "R9: not a retrieved passage" in dropped
    assert "quote is not in the passage" in dropped

    # an insight or improvement with no verified reference is not reported
    assert [i["insight"] for i in body["extracted_insights"]] == ["A deposit at booking reduces no-shows."]
    assert body["extracted_insights"][0]["ref_ids"] == ["R1"]
    assert body["extracted_insights"][0]["citations"] == ["[R1]"]  # every point cites its source
    assert body["extracted_insights"][0]["cross_domain"] is True
    assert [i["title"] for i in body["project_improvements"]] == ["Charge a small deposit"]
    assert body["project_improvements"][0]["citations"] == ["[R1]"]
    assert body["project_improvements"][0]["requirements"] == ["The app takes a deposit at booking."]

    # what the evidence does not cover is listed, not invented
    assert "Payment processor fees" in body["missing_data"]
    assert fake.calls == ["QueryExpansion", "EnrichmentResult"]
    assert body["retrieval"]["candidates"] >= 1


def test_parallel_searches_return_the_same_ranking(client, auth, project, db_session):
    """Step 2: the five angles are searched at the same time, and the ranking is unchanged."""
    from app.services.knowledge import retrieval

    _seed_document(db_session, project)
    user = db_session.scalar(select(User).where(User.email == "alice@example.com"))
    scope = retrieval.Scope(user_id=user.id, project_id=uuid.UUID(project["id"]))
    queries = [*SUB_QUERIES, "deposit at booking"]

    sequential = retrieval.search_many(db_session, queries, scope=scope, k=5, rerank=False)
    parallel = retrieval.search_many(db_session, queries, scope=scope, k=5, rerank=False, parallel=True)

    assert [[p.chunk_id for p in row] for row in sequential] == [[p.chunk_id for p in row] for row in parallel]
    assert all(row for row in parallel)  # every angle found the document


def test_enrichment_without_knowledge_says_so(client, auth, project, monkeypatch):
    fake = FakeEnrichmentProvider()
    monkeypatch.setattr("app.services.nlp.enrichment.get_llm", lambda: fake)

    response = client.post(f"/projects/{project['id']}/enrichment",
                           json={"prompt": "An app for booking barber shop appointments"}, headers=auth)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["prompt"] == "An app for booking barber shop appointments"
    assert body["core_intent"]  # the intent is always there, even without knowledge
    assert body["verified_references"] == []
    assert body["extracted_insights"] == []
    assert any("No knowledge was found" in line for line in body["missing_data"])
