"""QA & Status agent (/qa-agent): gate, status snapshot, visual test plumbing, fix proposals.

Playwright and Groq are never used: the visual runner and the LLM are replaced by fakes.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

import pytest

from app.api import qa_agent
from app.config import get_settings
from app.models.agent import AgentRun
from app.models.project import Project
from app.models.user import User
from app.services import visual_qa
from app.services.llm.base import LLMError, LLMResult
from tests.conftest import register_and_login

ADMIN_EMAIL = "qa-owner@example.com"


@pytest.fixture
def qa_on(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "enable_qa_agent", True)
    monkeypatch.setattr(settings, "qa_agent_admin_emails", ADMIN_EMAIL)
    qa_agent._TESTS.clear()
    yield settings
    qa_agent._TESTS.clear()


@pytest.fixture
def admin_auth(client):
    return register_and_login(client, ADMIN_EMAIL)


# ------------------------------------------------------------------------- gate


def test_every_route_is_404_when_disabled(client, auth, monkeypatch):
    monkeypatch.setattr(get_settings(), "enable_qa_agent", False)
    for method, path in [("get", "/qa-agent/status"), ("post", "/qa-agent/visual-test"),
                         ("get", "/qa-agent/visual-test/abc"), ("post", "/qa-agent/analyze-fix")]:
        assert getattr(client, method)(path, headers=auth).status_code == 404, path
        assert getattr(client, method)(path).status_code == 404, path  # even before auth


def test_non_admin_is_refused(client, auth, qa_on):
    assert client.get("/qa-agent/status", headers=auth).status_code == 403
    assert client.get("/qa-agent/status").status_code == 401


def test_active_admin_portal_account_is_allowed(client, auth, db_session, qa_on, monkeypatch):
    from app.models.admin import AdminUser

    monkeypatch.setattr(qa_on, "qa_agent_admin_emails", "")
    db_session.add(AdminUser(email="alice@example.com", status="active", password_hash="x"))
    db_session.commit()
    assert client.get("/qa-agent/status", headers=auth).status_code == 200


# ------------------------------------------------------------------------- status


def test_status_reports_database_worker_and_runs(client, admin_auth, db_session, qa_on):
    user = db_session.query(User).filter_by(email=ADMIN_EMAIL).one()
    project = Project(user_id=user.id, title="Status check", category="business")
    db_session.add(project)
    db_session.flush()
    now = datetime.now(timezone.utc)
    parent = AgentRun(project_id=project.id, agent_name="full_analysis", status="running",
                      started_at=now - timedelta(seconds=40))
    db_session.add(parent)
    db_session.flush()
    db_session.add_all([
        AgentRun(project_id=project.id, agent_name="understanding", status="succeeded", parent_run_id=parent.id,
                 started_at=now - timedelta(seconds=40), finished_at=now - timedelta(seconds=10),
                 tokens_in=300, tokens_out=200),
        AgentRun(project_id=project.id, agent_name="research", status="failed", parent_run_id=parent.id,
                 started_at=now - timedelta(seconds=9), finished_at=now - timedelta(seconds=2),
                 error_message="crawler timed out"),
        AgentRun(project_id=project.id, agent_name="evaluation", status="succeeded",
                 started_at=now - timedelta(hours=1), finished_at=now - timedelta(minutes=59)),
    ])
    db_session.commit()

    r = client.get("/qa-agent/status", headers=admin_auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["database"]["ok"] is True
    assert body["database"]["vector_store"] == "REAL[] fallback"  # the test DB has no pgvector
    assert body["worker"] == {"mode": "inline", "ok": True,
                              "detail": "JOBS_INLINE=true: jobs run inside the API process."}
    assert body["llm"]["keys_configured"] == 0 and body["llm"]["ok"] is False
    assert body["llm"]["smart_model"] == get_settings().llm_model_strong
    assert body["llm"]["tokens"]["daily_limit"] > 0

    runs = body["runs"]
    assert runs["last_24h"]["running"] == 1 and runs["last_24h"]["succeeded"] == 1
    [active] = runs["active"]
    assert active["project_title"] == "Status check"
    assert [s["agent_name"] for s in active["steps"]] == ["understanding", "research"]
    assert active["steps"][0]["duration_seconds"] == 30.0
    assert any(f["error_message"] == "crawler timed out" for f in runs["recent_failures"])
    assert runs["slowest_steps"][0]["agent_name"] in ("understanding", "evaluation")


def test_status_counts_groq_rate_limits(client, admin_auth, qa_on, monkeypatch):
    from app.services.llm import groq

    monkeypatch.setattr(groq, "_RATE_LIMIT_EVENTS", groq.deque(maxlen=10))
    groq._note_rate_limit(False)
    groq._note_rate_limit(True)
    llm = client.get("/qa-agent/status", headers=admin_auth).json()["llm"]
    assert llm["rate_limited_last_hour"] == 2
    assert llm["daily_cap_hits_last_24h"] == 1


# ------------------------------------------------------------------------- visual test


def _fake_report(report_id: str, options) -> visual_qa.VisualTestReport:
    report = visual_qa.VisualTestReport(id=report_id, base_url=options.base_url,
                                        started_at=datetime.now(timezone.utc))
    report.steps = [
        visual_qa.StepResult(name="Sign-in page loads"),
        visual_qa.StepResult(name="Mobile: dashboard layout", viewport="mobile", status="warning",
                             layout_issues=[visual_qa.LayoutIssue(kind="horizontal_scroll", detail="wide")]),
    ]
    report.cleanup = {"users": 1, "projects": 1}
    return report.finish()


def test_visual_test_runs_and_reports(client, admin_auth, qa_on, monkeypatch):
    seen = {}

    def fake_run(options, report_id, report_dir, timeout):
        seen["options"] = options
        return _fake_report(report_id, options)

    monkeypatch.setattr(visual_qa, "run_in_subprocess", fake_run)
    r = client.post("/qa-agent/visual-test", json={"wait": True, "include_pipeline": False}, headers=admin_auth)
    assert r.status_code == 202, r.text
    report = r.json()
    assert report["status"] == "warning"
    assert report["summary"] == {"passed": 1, "warning": 1, "failed": 0, "skipped": 0}
    assert seen["options"].base_url == qa_on.qa_agent_web_url
    again = client.get(f"/qa-agent/visual-test/{report['id']}", headers=admin_auth)
    assert again.status_code == 200 and again.json()["cleanup"] == {"users": 1, "projects": 1}


def test_only_one_visual_test_at_a_time(client, admin_auth, qa_on):
    qa_agent._TESTS["busy"] = visual_qa.VisualTestReport(id="busy", base_url="x", started_at=datetime.now(timezone.utc))
    assert client.post("/qa-agent/visual-test", json={}, headers=admin_auth).status_code == 409


def test_runner_without_playwright_reports_setup_hint(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def no_playwright(name, *args, **kwargs):
        if name.startswith("playwright"):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_playwright)
    report = visual_qa.run_suite(visual_qa.VisualTestOptions())
    assert report.status == "error" and "playwright install chromium" in report.setup_hint


def test_cleanup_removes_only_qa_users(db_session):
    real = User(email="real@example.com", password_hash="x", full_name="[QA_TEST] not really")
    look_alike = User(email=f"qa-agent-1@{visual_qa.QA_EMAIL_DOMAIN}", password_hash="x", full_name="Someone")
    db_session.add_all([real, look_alike])
    db_session.commit()
    other_run, _ = visual_qa.create_qa_user(db_session)  # another run's user, still in use
    started = datetime.now(timezone.utc)
    qa_user, _password = visual_qa.create_qa_user(db_session)
    db_session.add(Project(user_id=qa_user.id, title=f"{visual_qa.QA_TAG} demo", category="business"))
    stale, _ = visual_qa.create_qa_user(db_session)
    stale.created_at = started - visual_qa.STALE_AFTER - timedelta(minutes=1)
    db_session.commit()

    assert visual_qa.cleanup_qa_records(db_session, created_after=started) == {"users": 2, "projects": 1}
    emails = {u.email for u in db_session.query(User).all()}
    assert {"real@example.com", look_alike.email, other_run.email} <= emails
    assert qa_user.email not in emails and stale.email not in emails
    assert db_session.query(Project).count() == 0


def test_layout_probe_and_step_classification():
    issues = visual_qa.layout_issues_from_probe({
        "viewport": 390, "scrollWidth": 520,
        "offscreen": [{"selector": "table.wide", "right": 520}],
        "overlaps": [{"a": "button \"Save\"", "b": "a \"Help\"", "ratio": 0.6}],
    })
    assert [i.kind for i in issues] == ["horizontal_scroll", "offscreen", "overlap"]
    assert visual_qa.layout_issues_from_probe({"viewport": 390, "scrollWidth": 390}) == []

    step = visual_qa.StepResult(name="x")
    assert visual_qa.classify_step(step) == "passed"
    step.network_failures = [visual_qa.NetworkFailure(url="http://a/b", status=404)]
    assert visual_qa.classify_step(step) == "warning"
    step.network_failures.append(visual_qa.NetworkFailure(url="http://a/c", status=500))
    assert visual_qa.classify_step(step) == "failed"
    assert visual_qa.is_ignorable_request("http://localhost:8000/qa-agent/status")
    assert visual_qa.is_ignorable_request("http://x/page", "net::ERR_ABORTED")


# ------------------------------------------------------------------------- analyze & fix

FAILURE = {
    "step_name": "Run Research and check evidence (desktop)",
    "url": "http://localhost:3000/projects/123/research",
    "console_errors": ["pageerror: TypeError: cannot read properties of undefined (reading 'map')"],
    "network_failures": ["GET http://localhost:8000/projects/123/sources -> 500"],
    "pipeline_error": "research: crawler timed out",
}

GOOD_REPLY = {
    "root_cause": "The sources endpoint fails, so the page maps over undefined.",
    "severity": "high",
    "ux_or_code_improvements": [
        {"priority": 2, "title": "Show an error state", "detail": "Render ErrorNotice when sources fail."},
        {"priority": 1, "title": "Guard the list", "detail": "Default sources to [].",
         "file": "frontend/app/(app)/projects/[id]/research/page.tsx"},
    ],
    "suggested_patch": "--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\n",
}


def _repo_snapshot() -> dict[str, str]:
    files = [qa_agent.REPO_DIR / "frontend/app/(app)/projects/[id]/research/page.tsx",
             qa_agent.REPO_DIR / "backend/app/api/qa_agent.py"]
    return {str(f): hashlib.sha256(f.read_bytes()).hexdigest() for f in files}


def test_analyze_fix_returns_a_validated_proposal_and_writes_nothing(client, admin_auth, qa_on, monkeypatch):
    import app.services.llm as llm

    seen = {}

    def fake_generate(provider, messages, schema, **kwargs):
        seen["schema"], seen["tier"], seen["prompt"] = schema, kwargs.get("tier"), messages[-1].content
        return schema.model_validate(GOOD_REPLY), LLMResult(text="{}", model="fake-smart", tokens_in=10, tokens_out=5)

    monkeypatch.setattr(llm, "generate_json", fake_generate)
    monkeypatch.setattr(llm, "get_llm", lambda: object())
    before = _repo_snapshot()

    r = client.post("/qa-agent/analyze-fix", json=FAILURE, headers=admin_auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert seen["schema"] is qa_agent.FixSuggestion and seen["tier"].value == "strong"
    assert "crawler timed out" in seen["prompt"] and "research/page.tsx" in seen["prompt"]
    assert body["severity"] == "high" and body["applied"] is False
    assert [i["priority"] for i in body["ux_or_code_improvements"]] == [1, 2]
    assert body["suggested_patch"].startswith("--- a/x")
    assert body["related_file"] == "frontend/app/(app)/projects/[id]/research/page.tsx"
    assert _repo_snapshot() == before  # a proposal only: nothing on disk changed


def test_analyze_fix_rejects_an_invalid_model_reply(client, admin_auth, qa_on, monkeypatch):
    import app.services.llm as llm

    def bad_generate(provider, messages, schema, **kwargs):
        schema.model_validate({**GOOD_REPLY, "severity": "urgent"})  # raises ValidationError
        raise AssertionError("unreachable")

    def failing(provider, messages, schema, **kwargs):
        try:
            bad_generate(provider, messages, schema, **kwargs)
        except Exception as exc:  # what generate_json does after its repair attempt
            raise LLMError(str(exc)) from exc

    monkeypatch.setattr(llm, "generate_json", failing)
    monkeypatch.setattr(llm, "get_llm", lambda: object())
    r = client.post("/qa-agent/analyze-fix", json=FAILURE, headers=admin_auth)
    assert r.status_code == 502


def test_analyze_fix_without_groq_key_is_503(client, admin_auth, qa_on):
    r = client.post("/qa-agent/analyze-fix", json={"step_name": "x"}, headers=admin_auth)
    assert r.status_code == 503


def test_analyze_fix_validates_input(client, admin_auth, qa_on):
    assert client.post("/qa-agent/analyze-fix", json={"step_name": ""}, headers=admin_auth).status_code == 422


def test_related_file_never_leaves_the_repository():
    assert qa_agent._excerpt("../../Windows/win.ini") is None
    assert qa_agent.related_file(qa_agent.FailureReport(step_name="Run Understanding")) == \
        "backend/app/services/nlp/pipeline.py"
