"""Requirement-focused RAG: relevance, focused excerpts, research -> requirements, sources."""

from __future__ import annotations

import io
import json
import re

import pytest

from app.services.knowledge.focus import build_profile, focus, focused_text, is_relevant
from app.services.llm.base import LLMProvider, LLMResult

COFFEE = build_profile(
    "Coffee shop website",
    {"key_features": ["online pre-ordering with pickup times", "loyalty points"], "target_users": ["office workers"]},
    [{"description": "Customers can pre-order drinks and choose a pickup time", "priority": "must"},
     {"description": "Card payments are processed with Stripe", "priority": "must"}],
)


def test_a_short_idea_is_searched_by_its_needs_not_its_topic_word():
    assert COFFEE.topic[:2] == ["coffee", "shop"]
    needs = COFFEE.query_terms()
    assert "coffee" not in needs and {"pre-order", "pickup", "stripe", "loyalty"} <= set(needs)


def test_topic_word_alone_is_not_relevant():
    assert not is_relevant("Coffee prices rose 20% in 2024 after a drought in Brazil.", COFFEE)
    assert is_relevant("Cafes with mobile pre-order and pickup time slots win office workers.", COFFEE)


def test_focus_keeps_only_the_sentences_that_serve_the_requirements():
    doc = ("Coffee originated in Ethiopia centuries ago. The espresso machine was invented in Italy. "
           "Many coffee shops now let customers pre-order online and pick a pickup time, which cuts queues. "
           "Stripe payments make card checkout simple for small cafes. Arabica beans grow at altitude.")
    excerpts = focus(doc, COFFEE)
    texts = [e.text for e in excerpts]
    assert any("pre-order online" in t for t in texts) and any("Stripe" in t for t in texts)
    assert not any("Ethiopia" in t or "espresso" in t or "Arabica" in t for t in texts)
    assert all(e.need for e in excerpts)  # each excerpt says which requirement it serves
    assert len(focused_text(doc, COFFEE)) <= 450


# ---------------------------------------------------------------- research -> requirements


DOC = " ".join(
    f"Interview {i}: university students said verified reviews matter, and tutoring marketplaces in the EU "
    "must follow GDPR: students can request deletion of their personal data. Tutors expect weekly payouts."
    for i in range(30)
)


class FindingsLLM(LLMProvider):
    name, fast_model, strong_model = "fake", "fake-fast", "fake-strong"

    def __init__(self):
        self.prompts: list[str] = []

    def health(self):
        return True, "ok"

    def complete(self, messages, **kw) -> LLMResult:
        self.prompts.append(messages[1].content)
        # cite the finding that really holds the payouts sentence: the quote is checked against it
        payouts = re.search(r"\[(F\d+)\][^\n]*weekly payouts", messages[1].content)
        body = {"requirements": [
            {"req_type": "constraint", "description": "Students can request deletion of their personal data under GDPR",
             "priority": "must", "reason": "Interviews note GDPR duties.", "finding_ids": ["F1"],
             "evidence_quote": "students can request deletion of their personal data"},
            {"req_type": "functional", "description": "Tutors receive weekly payouts", "priority": "should",
             "reason": "Tutors expect weekly payouts.", "finding_ids": [f"[{payouts[1] if payouts else 'F1'}]"],
             "evidence_quote": "Tutors expect weekly payouts."},
            {"req_type": "functional", "description": "Refund students within 24 hours", "priority": "must",
             "reason": "Interviews ask for fast refunds.", "finding_ids": ["F1"],
             "evidence_quote": "students said refunds must arrive within 24 hours"},  # not in F1: dropped
            {"req_type": "functional", "description": "Tutors set their own hourly rate", "priority": "should",
             "reason": "Tutors want control.", "finding_ids": ["F1"]},  # no quote at all: dropped
            {"req_type": "functional", "description": "Offer a crypto wallet", "priority": "could",
             "reason": "No source.", "finding_ids": []},  # nothing behind it: dropped
            {"req_type": "functional", "description": "Use keystone pricing for every lesson", "priority": "could",
             "reason": "", "finding_ids": ["F1"]},  # no stated reason: dropped
            {"req_type": "functional", "description": "Students can search tutors by subject",
             "priority": "must", "reason": "dup", "finding_ids": ["F1"]},  # already in the spec: dropped
        ]}
        return LLMResult(text=json.dumps(body), model="fake-fast", tokens_in=30, tokens_out=40)


def _project(client, auth, expertise):
    r = client.post("/projects", json={
        "title": "Tutor finder", "expertise": expertise,
        "idea_text": "An AI platform that helps university students find affordable tutors, with verified "
                     "reviews and in-app scheduling.",
    }, headers=auth)
    pid = r.json()["id"]
    assert client.post(f"/projects/{pid}/understand", headers=auth).status_code == 202
    r = client.post(f"/projects/{pid}/documents",
                    files={"file": ("interviews.txt", io.BytesIO(DOC.encode()), "text/plain")}, headers=auth)
    assert r.status_code == 201, r.text
    return pid


@pytest.mark.parametrize("expertise,confirmed", [("technical", False), ("non_technical", True)])
def test_research_findings_become_requirements(client, auth, fake_llm, db_session, expertise, confirmed):
    from app.models.project import Project, ProjectVersion
    from app.services.research.findings import suggest_requirements

    pid = _project(client, auth, expertise)
    project = db_session.get(Project, pid)
    version = db_session.get(ProjectVersion, project.current_version_id)
    llm = FindingsLLM()
    rows, _, used = suggest_requirements(db_session, project, version, provider=llm)
    db_session.commit()
    assert used >= 1 and "[F1]" in llm.prompts[0] and "verified reviews" in llm.prompts[0].lower()
    made = [r.description for r in rows]
    # the payouts row stands only when its sentence reached the findings: its quote is checked there
    payouts_found = "weekly payouts" in llm.prompts[0]
    assert made[:2] == ["Students can request deletion of their personal data under GDPR",
                        "Tutors receive weekly payouts"][: 2 if payouts_found else 1]
    if not payouts_found:
        assert "Tutors receive weekly payouts" not in made
    assert "Offer a crypto wallet" not in made  # no finding behind it
    assert "Use keystone pricing for every lesson" not in made  # no reason given
    assert "Refund students within 24 hours" not in made  # hallucinated quote
    assert "Tutors set their own hourly rate" not in made  # no verbatim quote
    proof = rows[0].evidence[0]
    assert proof["verified"] is True and proof["score"] >= 88 and "deletion" in proof["quote"]
    if expertise == "technical":  # the extracted spec already says this: not added twice
        assert "Students can search tutors by subject" not in made
    assert all(r.source == "research" and r.confirmed is confirmed for r in rows)
    assert rows[0].rationale and rows[0].evidence[0]["excerpt"] and "GDPR" in rows[0].evidence[0]["excerpt"]

    reqs = client.get(f"/projects/{pid}/requirements", headers=auth).json()
    gdpr = next(r for r in reqs if "GDPR" in r["description"])
    assert gdpr["evidence"] and gdpr["rationale"]
    if expertise == "technical":
        # pending suggestions are not part of the spec until accepted
        from app.services.nlp.pipeline import requirement_lines

        db_session.refresh(version)
        assert not any("GDPR" in line for line in requirement_lines(version))
        accepted = client.patch(f"/projects/{pid}/requirements",
                                json={"requirements": [{"id": gdpr["id"], "confirmed": True}]}, headers=auth).json()
        row = next(r for r in accepted if r["id"] == gdpr["id"])
        assert row["confirmed"] and row["source"] == "research"  # accepted as is: label and evidence stay
        assert payouts_found  # this project's findings hold the payouts sentence
        payout = next(r for r in reqs if "payouts" in r["description"])
        assert client.delete(f"/projects/{pid}/requirements/{payout['id']}", headers=auth).status_code == 200
        left = client.get(f"/projects/{pid}/requirements", headers=auth).json()
        assert not any(r["id"] == payout["id"] for r in left)


def test_regeneration_keeps_pending_research_suggestions(client, auth, fake_llm, db_session):
    from app.models.project import Project, ProjectVersion
    from app.services.research.findings import suggest_requirements

    pid = _project(client, auth, "technical")
    project = db_session.get(Project, pid)
    suggest_requirements(db_session, project, db_session.get(ProjectVersion, project.current_version_id),
                         provider=FindingsLLM())
    db_session.commit()
    assert client.post(f"/projects/{pid}/requirements/regenerate", headers=auth).status_code == 202
    reqs = client.get(f"/projects/{pid}/requirements", headers=auth).json()
    assert any(r["source"] == "research" and not r["confirmed"] for r in reqs)


def test_sources_show_focused_highlights_ranked_by_relevance(client, auth, fake_llm):
    pid = _project(client, auth, "technical")
    off_topic = " ".join(f"Line {i}: tutors were common in ancient Rome and Greece." for i in range(30))
    client.post(f"/projects/{pid}/documents",
                files={"file": ("history.txt", io.BytesIO(off_topic.encode()), "text/plain")}, headers=auth)
    sources = client.get(f"/projects/{pid}/sources", headers=auth).json()
    assert [s["title"] for s in sources][0].startswith("interviews")  # the useful one first
    best = sources[0]
    assert best["relevant"] and best["highlights"] and best["needs"]
    assert all(len(h["text"]) <= 600 for h in best["highlights"])
    assert sources[-1]["relevance"] < best["relevance"]
    detail = client.get(f"/projects/{pid}/sources/{best['id']}", headers=auth).json()
    assert detail["highlights"] == best["highlights"]


def test_words_scattered_across_requirements_do_not_add_up():
    """Cases from a real run: general articles passed because unrelated words summed up."""
    profile = build_profile("Coffee Order Hub", {"key_features": ["online pre-ordering with pickup times"]}, [
        {"description": "Rate limiting is set to 100 requests per minute per IP address", "priority": "must"},
        {"description": "All network traffic uses TLS 1.3 encryption", "priority": "must"},
        {"description": "Card payments are processed with Stripe", "priority": "must"},
    ])
    assert not is_relevant("The problem with limit pricing is that once the entrant has entered the market, "
                           "the threat to deter entry is no longer credible.", profile)
    assert not is_relevant("Not all two-sided markets with strong positive network effects are optimally "
                           "supplied by a single platform.", profile)
    assert not is_relevant("In credit card networks, consumers require a unique account and a monthly bill.", profile)
    assert is_relevant("Encrypting all network traffic with TLS protects card data in transit.", profile)
    assert is_relevant("Many coffee shops let customers pre-order online and pick a pickup time.", profile)


def test_title_filler_words_do_not_make_an_article_about_the_subject():
    from app.services.knowledge.focus import is_specific

    profile = build_profile("Coffee Order Hub", {}, [
        {"description": "Customers can pre-order drinks and choose a pickup time", "priority": "must"}])
    assert profile.topic == ["coffee"]  # "order" and "hub" are not the subject
    assert not is_specific("Managers analyse the market in order to define a business model.", profile)
    assert is_specific("Coffee shops in Lahore added online ordering last year.", profile)


@pytest.mark.parametrize("title,reqs,good,bad", [
    (  # hardware: nothing about software or coffee in it
        "Soil moisture sensor for small farms",
        ["The sensor reports soil moisture every hour over LoRaWAN", "The battery lasts at least two years"],
        "Farmers using LoRaWAN soil moisture sensors cut irrigation water by a fifth.",
        "Moisture in the air causes paper to curl in old libraries.",
    ),
    (  # a service business
        "Mobile legal aid for tenants",
        ["Tenants can book a free consultation with a lawyer", "Eviction notices are reviewed within 48 hours"],
        "Tenants facing eviction notices who get a lawyer consultation are far less likely to lose their home.",
        "The history of Roman law shaped modern legal systems.",
    ),
])
def test_relevance_works_for_any_kind_of_idea(title, reqs, good, bad):
    from app.services.knowledge.focus import is_specific

    profile = build_profile(title, {}, [{"description": d, "priority": "must"} for d in reqs])
    assert is_relevant(good, profile) and is_specific(good, profile)
    assert not (is_relevant(bad, profile) and is_specific(bad, profile))


def test_repeated_text_does_not_crowd_out_other_facts(client, auth, fake_llm, db_session):
    """A document that repeats itself must still yield every distinct fact as a finding."""
    from app.models.project import Project, ProjectVersion
    from app.services.research.findings import gather_findings

    r = client.post("/projects", json={"title": "Tutor finder", "idea_text": "An app that helps students find tutors "
                                       "near campus and book sessions."}, headers=auth)
    pid = r.json()["id"]
    client.post(f"/projects/{pid}/understand", headers=auth)
    facts = ("Tutor platforms must verify tutor identity before the first session. "
             "Students searching for a tutor expect prices per hour to be shown. "
             "Tutor marketplaces see more bookings when reviews are shown. "
             "Tutor payouts are expected within a week. ")
    client.post(f"/projects/{pid}/documents",
                files={"file": ("facts.txt", io.BytesIO((facts * 8).encode()), "text/plain")}, headers=auth)
    project = db_session.get(Project, pid)
    version = db_session.get(ProjectVersion, project.current_version_id)
    findings, _ = gather_findings(db_session, project, version, [])
    texts = [f["excerpt"] for f in findings]
    assert len(texts) == len(set(texts)) == 4  # every fact once, none crowded out by copies


def test_authentic_evidence_rules_per_kind_of_source():
    from app.services.knowledge.focus import is_authentic

    profile = build_profile("Coffee Order Hub", {}, [
        {"description": "Customers browse the menu by category, size and milk type", "priority": "must"},
        {"description": "Passwords are hashed and every request is authorised by role", "priority": "must"},
        {"description": "Card payments use a PCI DSS compliant payment gateway", "priority": "must"},
    ])
    generic_web = "In credit card networks, card payments need a payment gateway, a card and a monthly bill."
    on_topic_web = "Coffee shops that take card payments online use a PCI DSS compliant payment gateway."
    columns = "Columns: customer_id, category, size, weight_class, price, milk_type, menu_code"
    guide = "Hash passwords with bcrypt and authorise every request by the caller's role."
    assert not is_authentic(generic_web, profile, "C", "web")  # crawled page not about the project
    assert is_authentic(on_topic_web, profile, "C", "web")
    assert is_authentic(generic_web, profile, "C", "upload")  # the user chose this document
    assert not is_authentic(columns, profile, "B", "dataset")  # column names are not evidence
    assert is_authentic(guide, profile, "B", "note")  # curated guidance covering a requirement


def test_insights_show_only_authentic_excerpts_grouped_by_requirement(client, auth, fake_llm):
    pid = _project(client, auth, "technical")  # tutoring idea + an interviews upload (KB-C)
    off_topic = " ".join(f"Line {i}: ancient Rome had public baths and long roads." for i in range(30))
    client.post(f"/projects/{pid}/documents",
                files={"file": ("history.txt", io.BytesIO(off_topic.encode()), "text/plain")}, headers=auth)
    r = client.get(f"/projects/{pid}/insights", headers=auth)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["knowledge_size"].get("C", 0) > 0
    texts = [i["text"] for g in data["groups"] for i in g["items"]]
    assert texts and all("Rome" not in t for t in texts)  # unrelated upload never shown
    assert all(g["need"] for g in data["groups"]) and len(texts) == len(set(texts))
    assert all(i["kb"] == "C" and i["source_type"] == "upload" for g in data["groups"] for i in g["items"])


# ---- subject words: brands, places and everyday words (research relevance)

def test_brand_title_takes_its_subject_from_who_it_serves_not_the_place():
    from app.services.knowledge.focus import build_profile

    profile = build_profile("FarmLink", {
        "problem": "Small vegetable farmers in Multan lose 30-40% of their harvest price",
        "target_users": ["small vegetable farmers in Multan"],
    })
    assert profile.topic == ["vegetable", "farm"]  # no brand namesakes, no city pages


def test_one_everyday_subject_word_is_not_enough():
    from app.services.knowledge.focus import build_profile, match_text

    profile = build_profile("Home Tiffin Service", {})
    assert match_text("Tiffin carriers deliver lunch to offices.", profile).topic
    assert not match_text("He returned home to Karachi in 1947.", profile).topic
    assert match_text("Home cooks fill a tiffin each morning.", profile).topic


def test_local_queries_search_the_sector_and_country_not_the_brand():
    from app.services.research.planner import local_queries

    queries = [q.query for q in local_queries(
        "FarmLink", "Multan, Pakistan", {"target_users": ["small vegetable farmers in Multan"]})]
    assert not any("FarmLink" in q for q in queries)
    assert "small vegetable farmers market in Multan Pakistan" in queries
    assert "agriculture Pakistan" in queries


def test_country_overview_articles_are_kept_only_for_the_ideas_sector():
    from app.services.research.sources import _place_overview, keywords

    words = keywords("vegetable farmers Pakistan")
    assert _place_overview("Agriculture in Pakistan", words)
    assert not _place_overview("Sport in Pakistan", words)
    assert not _place_overview("Agriculture in India", words)
