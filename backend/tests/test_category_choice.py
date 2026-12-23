"""A category the user picked survives understanding and steers every later agent."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.models.agent import AgentRun
from app.models.project import Project
from app.schemas.nlp import AutoSpec, StructuredIdea
from app.services.category_focus import BLUEPRINT_FOCUS, SPEC_FOCUS
from tests.conftest import IDEA, TOKENS, _result
from tests.test_orchestration import _analyse, fakes  # noqa: F401 - fixture

CATEGORIES = ("business", "software", "technology")


def _create(client, auth, **extra):
    r = client.post("/projects", json={"idea_text": IDEA, "expertise": "non_technical", **extra}, headers=auth)
    assert r.status_code == 201, r.text
    return r.json()


def _understand(client, auth, pid):
    r = client.post(f"/projects/{pid}/understand", headers=auth)
    assert r.status_code == 202, r.text
    return client.get(f"/projects/{pid}", headers=auth).json()


def _guess(monkeypatch, category):
    """The classifier would say ``category``, and the extraction echoes it whatever it was given."""
    from app.schemas.nlp import IdeaClassification
    from app.services.nlp import pipeline

    calls = []
    monkeypatch.setattr(pipeline, "classify_idea", lambda text: calls.append(text) or (
        IdeaClassification(category=category, confidence="high", rationale="guess"), _result()))
    monkeypatch.setattr(pipeline, "extract_idea", lambda text, given: (
        StructuredIdea(category=category, problem="Tutors are hard to vet"), _result()))
    return calls


@pytest.mark.parametrize("expertise", ["non_technical", "technical"])
@pytest.mark.parametrize("category", CATEGORIES)
def test_chosen_category_is_never_replaced_by_a_guess(
    client, auth, fake_llm, monkeypatch, db_session, category, expertise
):
    calls = _guess(monkeypatch, "software" if category == "business" else "business")
    project = _create(client, auth, title="Tutor finder", category=category, expertise=expertise)
    assert project["category"] == category
    assert db_session.scalar(select(Project)).category_chosen is True

    for _ in range(2):  # a second run keeps it too
        detail = _understand(client, auth, project["id"])
        structured = detail["version"]["structured_idea"]
        assert detail["category"] == structured["category"] == structured["classification"]["category"] == category
    assert calls == []  # no tokens spent on a guess
    run = db_session.scalars(select(AgentRun)).first()
    assert run.output_ref["category"] == category and run.tokens_in + run.tokens_out <= 3 * TOKENS


def test_without_a_choice_the_idea_is_still_classified(client, auth, fake_llm, monkeypatch, db_session):
    calls = _guess(monkeypatch, "technology")
    project = _create(client, auth)
    assert db_session.scalar(select(Project)).category_chosen is False
    assert _understand(client, auth, project["id"])["category"] == "technology" and len(calls) == 1


def test_unknown_category_is_rejected(client, auth):
    r = client.post("/projects", json={"idea_text": IDEA, "expertise": "non_technical", "category": "art"}, headers=auth)
    assert r.status_code == 422


def test_changing_the_category_later_is_a_choice_too(client, auth, fake_llm, monkeypatch):
    _guess(monkeypatch, "business")
    pid = _create(client, auth)["id"]
    assert _understand(client, auth, pid)["category"] == "business"
    r = client.patch(f"/projects/{pid}", json={"category": "technology"}, headers=auth)
    assert r.status_code == 200 and r.json()["category"] == "technology"
    structured = client.get(f"/projects/{pid}", headers=auth).json()["version"]["structured_idea"]
    assert structured["category"] == structured["classification"]["category"] == "technology"
    assert structured["user_text"] == IDEA  # the rest of the understanding is untouched
    assert _understand(client, auth, pid)["category"] == "technology"


@pytest.mark.parametrize("category", CATEGORIES)
def test_specification_writer_is_told_what_the_category_needs(monkeypatch, category):
    from app.services.nlp import autocomplete

    seen = []

    def generate(_llm, messages, schema, **_kwargs):
        seen.append(messages[0].content)
        return AutoSpec(brief="A long enough brief for the test."), _result()

    monkeypatch.setattr(autocomplete, "get_llm", lambda: None)
    monkeypatch.setattr(autocomplete, "generate_json", generate)
    autocomplete.autocomplete_spec(IDEA, category)
    assert f"Category: {category}" in seen[0]
    assert [c for c in CATEGORIES if SPEC_FOCUS[c] in seen[0]] == [category]


@pytest.mark.parametrize("category", CATEGORIES)
def test_full_analysis_follows_the_category_through_every_round(
    client, auth, fakes, monkeypatch, category  # noqa: F811
):
    """Launch plan for Business only; every other section is written for the chosen category."""
    from app.services.evaluation import improve

    _guess(monkeypatch, "software" if category == "business" else "business")
    fakes["evaluation"].bump = 8  # the improvement loop makes and re-understands new versions
    monkeypatch.setattr(improve, "get_llm", lambda: fakes["evaluation"])
    systems: dict[str, str] = {}
    provider = fakes["blueprint"]
    complete = provider.complete

    def record(messages, **kwargs):
        result = complete(messages, **kwargs)
        systems[provider.calls[-1]] = messages[0].content  # the fake names the schema it was asked for
        return result

    monkeypatch.setattr(provider, "complete", record)
    project = _create(client, auth, category=category)
    run = _analyse(client, auth, project)
    assert run["status"] == "succeeded", run

    detail = client.get(f"/projects/{project['id']}", headers=auth).json()
    assert detail["category"] == category and detail["version"]["version_no"] == 2
    bp = client.get(f"/projects/{project['id']}/artifacts", headers=auth).json()
    types = {a["artifact_type"] for a in bp["artifacts"]}
    assert bp["missing"] == [] and ("launch_plan" in types) is (category == "business")
    for name in ("ProductDesignResult", "ArchitectureResult", "SchemaResult", "ApiResult", "PrdResult", "RoadmapResult"):
        assert [c for c in CATEGORIES if BLUEPRINT_FOCUS[c] in systems[name]] == [category], name
