from __future__ import annotations

import uuid

from sqlalchemy import select

from app.models.agent import AgentRun
from app.models.user import User
from app.schemas.nlp import RequirementItem
from app.services.llm.base import LLMError
from tests.conftest import IDEA, TOKENS


def test_create_list_read_update_delete(client, auth, project):
    assert project["status"] == "draft"
    assert project["version"]["version_no"] == 1
    assert project["version"]["idea_text"] == IDEA
    assert project["requirements"] == []

    listed = client.get("/projects", headers=auth).json()
    assert [p["id"] for p in listed] == [project["id"]]

    pid = project["id"]
    r = client.patch(f"/projects/{pid}", json={"title": "Tutor finder v2"}, headers=auth)
    assert r.status_code == 200 and r.json()["title"] == "Tutor finder v2"

    assert client.delete(f"/projects/{pid}", headers=auth).status_code == 204
    assert client.get(f"/projects/{pid}", headers=auth).status_code == 404


def test_validation_rejects_short_idea(client, auth):
    r = client.post("/projects", json={"title": "abc", "idea_text": "too short"}, headers=auth)
    assert r.status_code == 422


def test_other_users_get_404(client, auth, other_auth, project, fake_llm):
    pid = project["id"]
    run_id = client.post(f"/projects/{pid}/understand", headers=auth).json()["run_id"]

    for method, path in [
        ("get", f"/projects/{pid}"),
        ("patch", f"/projects/{pid}"),
        ("delete", f"/projects/{pid}"),
        ("get", f"/projects/{pid}/requirements"),
        ("post", f"/projects/{pid}/understand"),
        ("post", f"/projects/{pid}/requirements/regenerate"),
        ("get", f"/projects/{pid}/versions"),
        ("get", f"/projects/{pid}/versions/1"),
        ("post", f"/projects/{pid}/versions/1/restore"),
        ("get", f"/runs/{run_id}"),
    ]:
        kwargs = {"json": {"title": "stolen"}} if method == "patch" else {}
        r = getattr(client, method)(path, headers=other_auth, **kwargs)
        assert r.status_code == 404, (method, path, r.status_code)

    assert client.get("/projects", headers=other_auth).json() == []
    # the owner still sees it untouched
    assert client.get(f"/projects/{pid}", headers=auth).json()["title"] == "Tutor finder"


def test_understand_extracts_structure_and_requirements(client, auth, project, fake_llm):
    pid = project["id"]
    r = client.post(f"/projects/{pid}/understand", headers=auth)
    assert r.status_code == 202
    assert r.json()["status"] == "succeeded"

    run = client.get(f"/runs/{r.json()['run_id']}", headers=auth).json()
    assert run["status"] == "succeeded"
    assert run["tokens_in"] + run["tokens_out"] == 4 * TOKENS  # classify, extract, requirements, suggestions

    detail = client.get(f"/projects/{pid}", headers=auth).json()
    assert detail["status"] == "ready"
    assert detail["category"] == "business"
    assert detail["version"]["structured_idea"]["problem"]
    assert len(detail["requirements"]) == 3


def test_pipeline_failure_marks_run_and_project_failed(
    client, auth, project, fake_llm, db_session
):
    fake_llm.fail_with = LLMError("model returned garbage")
    pid = project["id"]
    r = client.post(f"/projects/{pid}/understand", headers=auth)
    assert r.status_code == 502
    assert "garbage" in r.json()["detail"]

    detail = client.get(f"/projects/{pid}", headers=auth).json()
    assert detail["status"] == "failed"
    assert detail["requirements"] == []

    run = db_session.scalar(select(AgentRun))
    assert run.status == "failed"
    assert "garbage" in run.error_message
    assert run.finished_at is not None


def test_requirement_patch_is_atomic(client, auth, project, fake_llm):
    pid = project["id"]
    client.post(f"/projects/{pid}/understand", headers=auth)
    reqs = client.get(f"/projects/{pid}/requirements", headers=auth).json()

    bad = client.patch(
        f"/projects/{pid}/requirements",
        json={
            "requirements": [
                {"id": reqs[0]["id"], "confirmed": True},
                {"id": str(uuid.uuid4()), "confirmed": True},
            ]
        },
        headers=auth,
    )
    assert bad.status_code == 404
    after = client.get(f"/projects/{pid}/requirements", headers=auth).json()
    assert not any(r["confirmed"] for r in after), "a partial update leaked through"

    good = client.patch(
        f"/projects/{pid}/requirements",
        json={"requirements": [{"id": reqs[0]["id"], "confirmed": True, "priority": "could"}]},
        headers=auth,
    )
    assert good.status_code == 200
    row = next(r for r in good.json() if r["id"] == reqs[0]["id"])
    assert row["confirmed"] is True and row["priority"] == "could" and row["source"] == "user"


def test_regenerate_keeps_confirmed_and_user_rows(client, auth, project, fake_llm):
    pid = project["id"]
    client.post(f"/projects/{pid}/understand", headers=auth)
    reqs = client.get(f"/projects/{pid}/requirements", headers=auth).json()
    kept = reqs[0]
    client.patch(
        f"/projects/{pid}/requirements",
        json={"requirements": [{"id": kept["id"], "confirmed": True}]},
        headers=auth,
    )

    fake_llm.requirements = [
        RequirementItem(
            req_type="functional", description="Tutors can set availability", priority="must"
        ),
        # same text as the kept row: must not be duplicated
        RequirementItem(req_type="functional", description=kept["description"], priority="must"),
    ]
    r = client.post(f"/projects/{pid}/requirements/regenerate", headers=auth)
    assert r.status_code == 202, r.text

    after = client.get(f"/projects/{pid}/requirements", headers=auth).json()
    assert sorted(x["description"] for x in after) == sorted(
        [kept["description"], "Tutors can set availability"]
    )
    assert any(x["id"] == kept["id"] and x["confirmed"] for x in after)


def test_daily_token_limit_is_enforced(client, auth, project, fake_llm, db_session):
    user = db_session.scalar(select(User))
    user.daily_token_limit = 4 * TOKENS  # exactly one understanding run
    db_session.commit()

    pid = project["id"]
    assert client.post(f"/projects/{pid}/understand", headers=auth).status_code == 202
    blocked = client.post(f"/projects/{pid}/understand", headers=auth)
    assert blocked.status_code == 429
    assert "Daily AI token limit" in blocked.json()["detail"]
    regen = client.post(f"/projects/{pid}/requirements/regenerate", headers=auth)
    assert regen.status_code == 429


def test_understand_without_llm_key_fails_cleanly(client, auth, project, monkeypatch):
    import app.services.nlp.extraction as extraction
    from app.config import Settings
    from app.services.llm.groq import GroqProvider

    # no fake LLM here: the real provider, configured without a key
    monkeypatch.setattr(
        extraction, "get_llm", lambda: GroqProvider(Settings(groq_api_key=None))
    )

    r = client.post(f"/projects/{project['id']}/understand", headers=auth)
    assert r.status_code == 502
    assert "GROQ_API_KEY" in r.json()["detail"]


def test_failed_regeneration_keeps_project_ready(client, auth, project, fake_llm):
    pid = project["id"]
    client.post(f"/projects/{pid}/understand", headers=auth)
    fake_llm.fail_with = LLMError("rate limited")
    r = client.post(f"/projects/{pid}/requirements/regenerate", headers=auth)
    assert r.status_code == 502
    detail = client.get(f"/projects/{pid}", headers=auth).json()
    assert detail["status"] == "ready"
    assert len(detail["requirements"]) == 3


# ---------------------------------------------------------------- non-technical mode


def _non_technical_project(client, auth, **extra):
    r = client.post(
        "/projects",
        json={"idea_text": IDEA, "expertise": "non_technical", "help_level": "evaluate", **extra},
        headers=auth,
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_technical_project_still_needs_a_title(client, auth):
    r = client.post("/projects", json={"idea_text": IDEA}, headers=auth)
    assert r.status_code == 422
    r = client.post("/projects", json={"title": "Tutor finder", "idea_text": IDEA}, headers=auth)
    assert r.status_code == 201 and r.json()["expertise"] == "technical"


def test_non_technical_project_needs_only_the_idea(client, auth):
    project = _non_technical_project(client, auth)
    assert project["expertise"] == "non_technical"
    assert project["help_level"] == "everything"  # IdeaForm decides the depth too
    assert project["title"].startswith("An AI platform that helps")


def test_non_technical_understanding_completes_everything(client, auth, fake_llm):
    project = _non_technical_project(client, auth)
    pid = project["id"]
    r = client.post(f"/projects/{pid}/understand", headers=auth)
    assert r.status_code == 202 and r.json()["status"] == "succeeded", r.text

    detail = client.get(f"/projects/{pid}", headers=auth).json()
    assert detail["title"] == "Campus Tutor Match"  # named by IdeaForm
    structured = detail["version"]["structured_idea"]
    assert structured["user_text"] == IDEA  # the founder's own words are kept
    assert detail["version"]["idea_text"].startswith(IDEA) and "commission" in detail["version"]["idea_text"]
    assert structured["clarity"] == {"vague": False, "reasons": [], "questions": [], "auto_completed": True}
    assert structured["auto_completed"]["answers"][0]["answer"] == "University students"

    reqs = detail["requirements"]
    assert len(reqs) == 10 and all(r["confirmed"] for r in reqs)  # nothing left to confirm
    security = next(r for r in reqs if "authorised" in r["description"])
    assert security["priority"] == "must" and security["source"] == "ai_suggestion"
    # the fake marks "Core journey N" as extracted, but the founder never said it
    journeys = [r for r in reqs if r["description"].startswith("Core journey")]
    assert journeys and all(r["source"] == "ai_suggestion" for r in journeys)


def test_non_technical_short_spec_is_topped_up_from_extraction(client, auth, fake_llm):
    fake_llm.spec_rows = 2
    pid = _non_technical_project(client, auth)["id"]
    client.post(f"/projects/{pid}/understand", headers=auth)
    reqs = client.get(f"/projects/{pid}", headers=auth).json()["requirements"]
    assert len(reqs) == 3 + 3  # 2 journeys + security + 3 extracted rows, deduplicated


def test_non_technical_regeneration_works_from_the_users_words(client, auth, fake_llm):
    pid = _non_technical_project(client, auth)["id"]
    client.post(f"/projects/{pid}/understand", headers=auth)
    r = client.post(f"/projects/{pid}/requirements/regenerate", headers=auth)
    assert r.status_code == 202, r.text
    assert fake_llm.autocomplete_inputs == [IDEA, IDEA]  # never re-expands its own brief
    reqs = client.get(f"/projects/{pid}", headers=auth).json()["requirements"]
    assert len(reqs) == 10 and all(r["confirmed"] for r in reqs)  # replaced, not duplicated


def test_expertise_can_be_switched(client, auth, project):
    r = client.patch(f"/projects/{project['id']}", json={"expertise": "non_technical"}, headers=auth)
    assert r.status_code == 200 and r.json()["expertise"] == "non_technical"
    r = client.patch(f"/projects/{project['id']}", json={"expertise": "expert"}, headers=auth)
    assert r.status_code == 422


def test_non_technical_spec_is_grounded_in_rag_evidence(client, auth, fake_llm):
    """The spec writer receives knowledge-base passages for the idea (here: an uploaded doc)."""
    import io

    pid = _non_technical_project(client, auth)["id"]
    doc = " ".join(
        f"Survey {i}: university students compare tutor prices and want verified reviews." for i in range(30)
    )
    r = client.post(
        f"/projects/{pid}/documents",
        files={"file": ("survey.txt", io.BytesIO(doc.encode()), "text/plain")},
        headers=auth,
    )
    assert r.status_code == 201, r.text
    client.post(f"/projects/{pid}/understand", headers=auth)
    context = fake_llm.autocomplete_context[-1]
    assert "verified reviews" in context["evidence"] and "[E1]" in context["evidence"]
    assert context["current_spec"] == ""  # first version: written from the founder's words
    used = client.get(f"/projects/{pid}", headers=auth).json()["version"]["structured_idea"]["auto_completed"]
    assert used["evidence_used"] >= 1 and used["built_on_previous"] is False


def test_location_is_taken_only_when_the_user_said_it():
    from types import SimpleNamespace

    from app.services.nlp.pipeline import adopt_location

    words = "A tool library for my neighbours in Lahore, starting with drills."
    p = SimpleNamespace(location=None)
    adopt_location(p, "Austin, Texas", words)  # a model guess the user never wrote
    assert p.location is None
    adopt_location(p, "Lahore, Pakistan", words)
    assert p.location == "Lahore, Pakistan"
    adopt_location(p, "Karachi, Pakistan", "a Karachi shop")  # a given location is never replaced
    assert p.location == "Lahore, Pakistan"


def test_project_location_from_the_wizard_reaches_the_spec_writer(client, auth, fake_llm):
    r = client.post("/projects", json={"idea_text": IDEA, "expertise": "non_technical",
                                       "location": " Lahore, Pakistan "}, headers=auth)
    assert r.status_code == 201 and r.json()["location"] == "Lahore, Pakistan"
    client.post(f"/projects/{r.json()['id']}/understand", headers=auth)
    assert fake_llm.autocomplete_context[-1]["location"] == "Lahore, Pakistan"
    r = client.patch(f"/projects/{r.json()['id']}", json={"location": "Karachi, Pakistan"}, headers=auth)
    assert r.status_code == 200 and r.json()["location"] == "Karachi, Pakistan"
