"""Requirement suggestions, custom requirements and the plan advisor through the API (DB tests)."""

from __future__ import annotations

import pytest

from tests.evaluation_fakes import FakeEvalProvider
from tests.test_evaluation_api import _evaluate, _with_evidence


@pytest.fixture
def fake_advisor(monkeypatch, fake_llm):
    from app.services.evaluation import advisor, agent, improve

    provider = FakeEvalProvider()
    for module in (agent, improve, advisor):
        monkeypatch.setattr(module, "get_llm", lambda: provider)
    monkeypatch.setattr(agent, "_lookup_websites", lambda *a, **k: {})
    return provider


def test_suggestions_can_be_added_dismissed_and_custom_requirements_managed(client, auth, project, fake_llm):
    pid = project["id"]
    assert client.post(f"/projects/{pid}/understand", headers=auth).status_code == 202
    detail = client.get(f"/projects/{pid}", headers=auth).json()
    suggestions = detail["version"]["structured_idea"]["requirement_suggestions"]
    assert len(suggestions) == 1 and suggestions[0]["status"] == "open"
    assert suggestions[0]["addresses"] == "How it makes money"

    r = client.post(
        f"/projects/{pid}/requirements",
        json={"req_type": "assumption", "description": suggestions[0]["description"],
              "priority": "should", "suggestion_id": suggestions[0]["id"]},
        headers=auth,
    )
    assert r.status_code == 201, r.text
    added = next(x for x in r.json() if x["description"] == suggestions[0]["description"])
    assert added["source"] == "user" and added["confirmed"] is True
    detail = client.get(f"/projects/{pid}", headers=auth).json()
    assert detail["version"]["structured_idea"]["requirement_suggestions"][0]["status"] == "added"

    custom = client.post(
        f"/projects/{pid}/requirements",
        json={"req_type": "constraint", "description": "Launches in Lahore first", "priority": "must"},
        headers=auth,
    ).json()
    row = next(x for x in custom if x["description"] == "Launches in Lahore first")

    # regeneration and a full re-run keep what the user added
    assert client.post(f"/projects/{pid}/requirements/regenerate", headers=auth).status_code == 202
    assert client.post(f"/projects/{pid}/understand", headers=auth).status_code == 202
    after = client.get(f"/projects/{pid}/requirements", headers=auth).json()
    assert {added["id"], row["id"]} <= {x["id"] for x in after}

    fresh = client.post(f"/projects/{pid}/requirements/suggestions", headers=auth)
    assert fresh.status_code == 200, fresh.text
    open_one = next(
        s for s in fresh.json()["version"]["structured_idea"]["requirement_suggestions"] if s["status"] == "open"
    )
    dismissed = client.post(f"/projects/{pid}/requirements/suggestions/{open_one['id']}/dismiss", headers=auth)
    assert dismissed.status_code == 200
    assert client.post(f"/projects/{pid}/requirements/suggestions/nope/dismiss", headers=auth).status_code == 404

    r = client.delete(f"/projects/{pid}/requirements/{row['id']}", headers=auth)
    assert r.status_code == 200 and row["id"] not in {x["id"] for x in r.json()}
    r = client.patch(
        f"/projects/{pid}/requirements",
        json={"requirements": [{"id": added["id"], "req_type": "constraint"}]},
        headers=auth,
    )
    assert next(x for x in r.json() if x["id"] == added["id"])["req_type"] == "constraint"


def test_advisor_recommends_and_applies_changes(client, auth, project, fake_advisor):
    pid = project["id"]
    _with_evidence(client, auth, project)
    _evaluate(client, auth, project)
    before = client.get(f"/projects/{pid}/requirements", headers=auth).json()

    assert client.get(f"/projects/{pid}/advice", headers=auth).json()["run_id"] is None
    r = client.post(f"/projects/{pid}/advise", headers=auth)
    assert r.status_code == 202 and r.json()["status"] == "succeeded", r.text
    advice = client.get(f"/projects/{pid}/advice", headers=auth).json()
    recs = {x["kind"]: x for x in advice["recommendations"]}
    assert set(recs) == {"add_requirement", "update_requirement", "update_idea"}  # R99 skipped
    assert any("does not exist" in n for n in advice["notes"])
    assert recs["add_requirement"]["priority"] == "should"  # AI advice tops out at should
    assert recs["add_requirement"]["evidence_ids"] == ["E1"]  # unknown E99 dropped
    assert recs["update_requirement"]["target_requirement_id"] == before[0]["id"]
    assert advice["is_current"] is True and advice["evidence"][0]["id"] == "E1"

    r = client.post(
        f"/projects/{pid}/advice/{advice['run_id']}/apply",
        json={"decisions": [
            {"id": recs["add_requirement"]["id"], "decision": "accepted"},
            {"id": recs["update_requirement"]["id"], "decision": "edited",
             "edited_text": "Students can filter tutors by subject and rating."},
            {"id": recs["update_idea"]["id"], "decision": "accepted"},
        ]},
        headers=auth,
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["added"], out["updated"], out["idea_changes"]) == (1, 1, 1)
    assert out["new_version_no"] == 2
    detail = client.get(f"/projects/{pid}", headers=auth).json()
    assert detail["version"]["version_no"] == 2
    texts = {x["description"] for x in detail["requirements"]}
    assert "Students can filter tutors by subject and rating." in texts
    assert recs["add_requirement"]["text"] in texts
    statuses = {x["kind"]: x["status"] for x in out["advice"]["recommendations"]}
    assert statuses == {"add_requirement": "accepted", "update_requirement": "edited", "update_idea": "accepted"}

    again = client.post(
        f"/projects/{pid}/advice/{advice['run_id']}/apply",
        json={"decisions": [{"id": "missing", "decision": "accepted"}]},
        headers=auth,
    )
    assert again.status_code == 404
