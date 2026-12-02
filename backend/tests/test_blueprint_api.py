"""Phase 4 through the API: generate, list, regenerate one section, edit, history (DB tests).

The LLM is a schema-aware fake (``tests/blueprint_fakes.py``); understanding uses the
shared fake from ``conftest``.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.models.agent import AgentRun, ProjectArtifact
from tests.blueprint_fakes import FakeBlueprintProvider, FakeSearch
from tests.conftest import register_and_login

TYPES = ["ui_ux", "architecture", "database_schema", "api_spec", "prd", "roadmap"]
# the fake understanding classifies the idea as business, which adds the startup launch plan
BUSINESS = TYPES + ["launch_plan"]


@pytest.fixture
def fake_blueprint(monkeypatch, fake_llm):
    from app.services.blueprint import agent

    provider = FakeBlueprintProvider()
    provider.search = FakeSearch()
    monkeypatch.setattr(agent, "get_llm", lambda: provider)
    monkeypatch.setattr(agent.discovery, "get_search_provider", lambda: provider.search)
    return provider


def _generate(client, auth, project):
    r = client.post(f"/projects/{project['id']}/blueprint", headers=auth)
    assert r.status_code == 202, r.text
    assert r.json()["status"] == "succeeded"
    r = client.get(f"/projects/{project['id']}/artifacts", headers=auth)
    assert r.status_code == 200, r.text
    return r.json()


def test_one_idea_produces_a_complete_blueprint(client, auth, project, fake_blueprint, db_session):
    before = client.get(f"/projects/{project['id']}/artifacts", headers=auth).json()
    assert before["artifacts"] == [] and before["missing"] == TYPES and before["has_evaluation"] is False

    bp = _generate(client, auth, project)
    assert bp["missing"] == [] and bp["version_no"] == 1
    assert [a["artifact_type"] for a in bp["artifacts"]] == BUSINESS
    for a in bp["artifacts"]:
        assert a["artifact_version"] == 1 and a["edited_by_user"] is False and a["format"] == "markdown"
        assert a["content"].startswith("# ") and a["stale_inputs"] == []
        assert a["data"]["prompt_version"] == "blueprint/v2" and "result" in a["data"]
    by_type = {a["artifact_type"]: a for a in bp["artifacts"]}
    assert "```mermaid\nflowchart LR" in by_type["architecture"]["content"]
    assert "```mermaid\nerDiagram" in by_type["database_schema"]["content"]
    assert by_type["roadmap"]["data"]["based_on"] == {t: 1 for t in TYPES[:-1]}
    assert any("not been evaluated" in n for n in by_type["prd"]["data"]["notices"])
    assert any("KB-B" in n for n in by_type["architecture"]["data"]["notices"])
    assert by_type["roadmap"]["data"]["notices"] == []  # notices only where they apply

    run = db_session.scalar(select(AgentRun).where(AgentRun.agent_name == "blueprint"))
    assert run.status == "succeeded" and run.prompt_version == "blueprint/v2" and run.tokens_in > 0
    assert run.output_ref["sections"] == {t: 1 for t in BUSINESS}
    # the project had no structure yet, so understanding ran first on its own run
    assert db_session.scalar(select(AgentRun).where(AgentRun.agent_name == "understanding"))
    assert fake_blueprint.calls.count("ProductDesignResult") == 1


def test_regenerating_one_section_leaves_the_rest_alone(client, auth, project, fake_blueprint, db_session):
    bp = _generate(client, auth, project)
    ids_before = {a["artifact_type"]: a["id"] for a in bp["artifacts"]}
    fake_blueprint.calls.clear()

    r = client.post(
        f"/projects/{project['id']}/artifacts/database_schema/regenerate",
        json={"instructions": "Use soft deletes everywhere."},
        headers=auth,
    )
    assert r.status_code == 202, r.text
    assert fake_blueprint.calls == ["SchemaResult"]  # nothing else was redone
    assert "Use soft deletes everywhere." in fake_blueprint.prompts["SchemaResult"]

    after = {a["artifact_type"]: a for a in client.get(f"/projects/{project['id']}/artifacts", headers=auth).json()["artifacts"]}
    assert after["database_schema"]["artifact_version"] == 2
    assert after["database_schema"]["instructions"] == "Use soft deletes everywhere."
    for t in TYPES:
        if t != "database_schema":
            assert after[t]["id"] == ids_before[t] and after[t]["artifact_version"] == 1
    # sections built on the old schema are now marked stale
    assert after["api_spec"]["stale_inputs"] == ["database_schema"]
    assert after["roadmap"]["stale_inputs"] == ["database_schema"]
    assert after["prd"]["stale_inputs"] == []

    history = client.get(f"/projects/{project['id']}/artifacts/database_schema/history", headers=auth).json()
    assert [h["artifact_version"] for h in history] == [2, 1]
    assert db_session.query(ProjectArtifact).count() == 8  # 7 sections (business) + the regenerated schema


def test_user_edit_creates_a_new_version(client, auth, project, fake_blueprint):
    bp = _generate(client, auth, project)
    prd = next(a for a in bp["artifacts"] if a["artifact_type"] == "prd")

    r = client.patch(f"/artifacts/{prd['id']}", json={"content": prd["content"] + "\n## Notes\n\nPilot at one campus.\n"}, headers=auth)
    assert r.status_code == 201, r.text
    edited = r.json()
    assert edited["artifact_version"] == 2 and edited["edited_by_user"] is True and edited["id"] != prd["id"]
    assert "Pilot at one campus." in edited["content"]

    assert client.get(f"/artifacts/{prd['id']}", headers=auth).json()["content"] == prd["content"]  # v1 kept
    latest = client.get(f"/projects/{project['id']}/artifacts", headers=auth).json()
    by_type = {a["artifact_type"]: a for a in latest["artifacts"]}
    assert by_type["prd"]["id"] == edited["id"]
    assert by_type["roadmap"]["stale_inputs"] == ["prd"]

    same = client.patch(f"/artifacts/{edited['id']}", json={"content": edited["content"]}, headers=auth)
    assert same.status_code == 422

    # the roadmap regenerated after the edit sees the user's text
    client.post(f"/projects/{project['id']}/artifacts/roadmap/regenerate", json={}, headers=auth)
    assert "PRD (edited by the user)" in fake_blueprint.prompts["RoadmapResult"]
    assert "Pilot at one campus." in fake_blueprint.prompts["RoadmapResult"]


def test_validation_and_ownership(client, auth, project, fake_blueprint):
    pid = project["id"]
    assert client.post(f"/projects/{pid}/artifacts/business_plan/regenerate", json={}, headers=auth).status_code == 422
    assert client.post(f"/projects/{pid}/artifacts/prd/regenerate", json={"instructions": "x" * 2001},
                       headers=auth).status_code == 422
    bp = _generate(client, auth, project)
    artifact_id = bp["artifacts"][0]["id"]

    other = register_and_login(client, "mallory@example.com")
    assert client.post(f"/projects/{pid}/blueprint", headers=other).status_code == 404
    assert client.get(f"/projects/{pid}/artifacts", headers=other).status_code == 404
    assert client.post(f"/projects/{pid}/artifacts/prd/regenerate", json={}, headers=other).status_code == 404
    assert client.get(f"/artifacts/{artifact_id}", headers=other).status_code == 404
    assert client.patch(f"/artifacts/{artifact_id}", json={"content": "mine now"}, headers=other).status_code == 404
    assert client.get(f"/projects/{pid}/artifacts?version=9", headers=auth).status_code == 404


def test_failed_section_marks_run_failed_and_keeps_finished_ones(client, auth, project, monkeypatch, fake_llm, db_session):
    from app.services.blueprint import agent

    provider = FakeBlueprintProvider(fail_on="ApiResult")
    monkeypatch.setattr(agent, "get_llm", lambda: provider)
    r = client.post(f"/projects/{project['id']}/blueprint", headers=auth)
    assert r.status_code == 502 and "Blueprint failed" in r.json()["detail"]

    run = db_session.scalar(select(AgentRun).where(AgentRun.agent_name == "blueprint"))
    db_session.refresh(run)
    assert run.status == "failed" and "model unavailable" in run.error_message
    bp = client.get(f"/projects/{project['id']}/artifacts", headers=auth).json()
    assert [a["artifact_type"] for a in bp["artifacts"]] == ["ui_ux", "architecture", "database_schema"]
    assert bp["missing"] == ["api_spec", "prd", "roadmap", "launch_plan"]


# ---------------------------------------------------------------- startup launch plan (business)


def test_business_launch_plan_names_only_programmes_the_search_found(
    client, auth, fake_blueprint, fake_llm, db_session
):
    r = client.post("/projects", json={
        "title": "Tutor finder", "category": "business", "location": "Lahore, Pakistan",
        "idea_text": "An app that helps university students find affordable tutors near campus.",
    }, headers=auth)
    assert r.status_code == 201 and r.json()["location"] == "Lahore, Pakistan"
    project = r.json()
    bp = _generate(client, auth, project)
    plan = next(a for a in bp["artifacts"] if a["artifact_type"] == "launch_plan")
    assert plan["title"] == "Startup launch plan" and plan["data"]["based_on"] == {"prd": 1, "roadmap": 1}

    # the local search ran for the founder's place
    assert fake_blueprint.search.queries and all("Lahore, Pakistan" in q for q in fake_blueprint.search.queries)
    prompt = fake_blueprint.prompts["LaunchPlanResult"]
    assert "LOCATION: Lahore, Pakistan" in prompt and "Campus Launchpad Incubator" in prompt

    content = plan["content"]
    assert "## Incubators, accelerators and funding in Lahore, Pakistan" in content
    assert "Campus Launchpad Incubator [R1]" in content and "https://launchpad.test/apply" in content
    # an organisation the search never mentioned, or a made-up citation, is removed
    assert "Imaginary Founders Fund" not in content.split("## Review notes")[0]
    assert "Ghost Accelerator" not in content.split("## Review notes")[0]
    assert "Removed 3 programme(s) or case studies" in content
    cases = content.split("## Startups that succeeded with a similar idea")[1].split("##")[0]
    assert "**TutorLink** [R3]" in cases and "https://stories.test/tutorlink" in cases
    assert "Fake Unicorn Labs" not in cases
    assert "- Apply to the Campus Launchpad Incubator" in content  # found by the search: kept
    assert "- Win a fund grant" in content and "Replaced names the search did not confirm" in content
    assert "- Book 20 interviews" in content and "[ ]" not in content and "## Local sources (web search)" in content


def test_launch_plan_is_business_only(client, auth, fake_blueprint, monkeypatch):
    from app.services.nlp import pipeline
    from app.schemas.nlp import IdeaClassification
    from tests.conftest import _result

    monkeypatch.setattr(pipeline, "classify_idea", lambda text: (
        IdeaClassification(category="software", confidence="high", rationale="app"), _result()))
    r = client.post("/projects", json={"title": "Tutor finder", "category": "software",
                                       "idea_text": "A web app that schedules tutoring sessions for students."},
                    headers=auth)
    project = r.json()
    bp = _generate(client, auth, project)
    assert [a["artifact_type"] for a in bp["artifacts"]] == TYPES and bp["missing"] == []
    assert fake_blueprint.search.queries == []  # no local search for a software project
    r = client.post(f"/projects/{project['id']}/artifacts/launch_plan/regenerate", json={}, headers=auth)
    assert r.status_code == 422 and "business" in r.json()["detail"]


def test_launch_plan_without_a_location_stays_general(client, auth, fake_blueprint, db_session):
    r = client.post("/projects", json={
        "title": "Tutor finder", "category": "business",
        "idea_text": "An app that helps university students find affordable tutors near campus.",
    }, headers=auth)
    fake_blueprint.search.hits = []
    _generate(client, auth, r.json())
    assert all(" in " not in q.split("startup")[-1] or "Lahore" not in q for q in fake_blueprint.search.queries)
    run = db_session.scalar(select(AgentRun).where(AgentRun.agent_name == "blueprint"))
    assert any("No location is known" in n for n in run.output_ref["notices"])
    plan = client.get(f"/projects/{r.json()['id']}/artifacts", headers=auth).json()
    content = next(a for a in plan["artifacts"] if a["artifact_type"] == "launch_plan")["content"]
    assert "No location is known" in content or "not set up on this server" in content


def test_launch_plan_lists_real_places_near_the_founder(client, auth, fake_blueprint, monkeypatch):
    """Coworking spaces and incubators come from OpenStreetMap, never from the model, and the
    plan may name an incubator only because the mapped place is one of its sources."""
    from app.services.blueprint import agent

    places = [
        {"kind": "incubator", "name": "Arfa Software Technology Park", "address": "Ferozepur Road, Lahore",
         "website": "", "osm_url": "https://www.openstreetmap.org/way/1"},
        {"kind": "workspace", "name": "Desk Hub", "address": "", "website": "https://deskhub.test",
         "osm_url": "https://www.openstreetmap.org/node/2"},
    ]
    asked: list[str] = []
    monkeypatch.setattr(agent.openweb, "local_places", lambda db, place, **kw: asked.append(place) or places)
    r = client.post("/projects", json={
        "title": "Tutor finder", "category": "business", "location": "Lahore, Pakistan",
        "idea_text": "An app that helps university students find affordable tutors near campus.",
    }, headers=auth)
    _generate(client, auth, r.json())
    assert asked == ["Lahore, Pakistan"]
    prompt = fake_blueprint.prompts["LaunchPlanResult"]
    assert "Arfa Software Technology Park is an incubator, accelerator or technology park in Lahore" in prompt
    plan = client.get(f"/projects/{r.json()['id']}/artifacts", headers=auth).json()
    launch = next(a for a in plan["artifacts"] if a["artifact_type"] == "launch_plan")
    content = launch["content"]
    table = content.split("## Places to work from in")[1].split("\n## ")[0]
    assert "| Arfa Software Technology Park | Incubator / tech park | Ferozepur Road, Lahore |" in table
    assert "[website](https://deskhub.test) · [map](https://www.openstreetmap.org/node/2)" in table
    assert [w["name"] for w in launch["data"]["result"]["workspaces"]] == ["Arfa Software Technology Park", "Desk Hub"]
    assert "## Start cheaply: where to work or sell from" in content


def test_places_known_only_from_the_map_get_no_invented_application_steps():
    from app.schemas.blueprint import LaunchPlanResult, SupportProgram
    from app.services.blueprint.render import review_launch_plan

    refs = [{"id": "R1", "title": "ICMA Incubator (OpenStreetMap)", "url": "https://osm.test/1",
             "content": "ICMA Incubator is an incubator in Karachi, mapped in OpenStreetMap."}]
    plan = LaunchPlanResult(support_programs=[SupportProgram(
        name="ICMA Incubator", kind="incubator", how_to_apply="Fill out the online form by June", reference_ids=["R1"])])
    review_launch_plan(plan, refs)
    assert plan.support_programs[0].how_to_apply.startswith("Visit or contact them")

