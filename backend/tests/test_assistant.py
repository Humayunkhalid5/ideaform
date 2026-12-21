"""Project assistant: owner-only access, the time estimate, and the Groq -> Gemini fallback.

No real provider is called: both are replaced by fakes.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.config import get_settings
from app.models.agent import AgentRun
from app.models.project import Project
from app.services import assistant
from app.services.llm.base import LLMError, LLMNotConfigured, LLMResult


class FakeProvider:
    def __init__(self, name: str, fail: Exception | None = None, configured: bool = True):
        self.name, self.fail, self.configured, self.seen = name, fail, configured, []

    def complete(self, messages, **kwargs):
        self.seen.append(messages)
        if self.fail:
            raise self.fail
        return LLMResult(text=f"answer from {self.name}", model=f"{self.name}-model", tokens_in=30, tokens_out=20)


@pytest.fixture(autouse=True)
def _reset_limits():
    assistant._ASKS.clear()
    yield
    assistant._ASKS.clear()


def _use(monkeypatch, *providers):
    monkeypatch.setattr(assistant, "_providers", lambda: list(providers))


def test_owner_gets_a_short_answer_with_progress(client, auth, project, monkeypatch):
    groq = FakeProvider("groq")
    _use(monkeypatch, groq)
    r = client.post(f"/projects/{project['id']}/assistant", json={"question": "How far along is it?"}, headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["answer"] == "answer from groq" and body["provider"] == "groq"
    assert body["progress"]["state"] == "not_started"
    assert body["progress"]["estimate"]
    # the model sees the project's data, not a request to dump it
    data = groq.seen[0][1].content
    assert "PROJECT DATA" in data and "Tutor finder" in data


def test_other_users_project_is_not_found(client, other_auth, project, monkeypatch):
    _use(monkeypatch, FakeProvider("groq"))
    r = client.post(f"/projects/{project['id']}/assistant", json={"question": "hi"}, headers=other_auth)
    assert r.status_code == 404
    assert client.post(f"/projects/{project['id']}/assistant", json={"question": "hi"}).status_code == 401


def test_disabled_answers_404(client, auth, project, monkeypatch):
    monkeypatch.setattr(get_settings(), "enable_project_assistant", False)
    assert client.get(f"/projects/{project['id']}/assistant/progress", headers=auth).status_code == 404


def test_falls_back_to_gemini_when_groq_fails(client, auth, project, monkeypatch):
    gemini = FakeProvider("gemini")
    _use(monkeypatch, FakeProvider("groq", fail=LLMError("rate limited")), gemini)
    r = client.post(f"/projects/{project['id']}/assistant", json={"question": "What is done?"}, headers=auth)
    assert r.status_code == 200 and r.json()["provider"] == "gemini"


def test_no_provider_answers_503(client, auth, project, monkeypatch):
    _use(monkeypatch, FakeProvider("groq", fail=LLMNotConfigured("no key")))
    r = client.post(f"/projects/{project['id']}/assistant", json={"question": "What is done?"}, headers=auth)
    assert r.status_code == 503
    assert "key" not in r.json()["detail"].lower()


def test_question_limit_per_hour(client, auth, project, monkeypatch):
    monkeypatch.setattr(get_settings(), "assistant_max_questions_per_hour", 2)
    _use(monkeypatch, FakeProvider("groq"))
    url = f"/projects/{project['id']}/assistant"
    assert client.post(url, json={"question": "a"}, headers=auth).status_code == 200
    assert client.post(url, json={"question": "b"}, headers=auth).status_code == 200
    assert client.post(url, json={"question": "c"}, headers=auth).status_code == 429


def test_running_analysis_reports_steps_and_time_left(client, auth, project, db_session):
    project_row = db_session.get(Project, uuid.UUID(project["id"]))
    now = datetime.now(timezone.utc)
    db_session.add(AgentRun(
        project_id=project_row.id, agent_name="analysis", status="running", started_at=now - timedelta(seconds=60),
        output_ref={"steps": [
            {"step": "understanding", "status": "succeeded", "seconds": 20},
            {"step": "first_sources", "status": "succeeded", "seconds": 10},
            {"step": "research", "status": "running"},
        ]},
    ))
    db_session.commit()
    r = client.get(f"/projects/{project['id']}/assistant/progress", headers=auth)
    assert r.status_code == 200
    body = r.json()
    assert body["state"] == "running"
    assert "Understanding" in body["steps_done"] and body["steps_running"] == ["Research"]
    assert body["remaining_seconds"] > 0 and body["elapsed_seconds"] >= 59
    assert body["estimate"].startswith("about") or body["estimate"] == "under a minute"


def test_humanize_seconds():
    assert assistant.humanize_seconds(30) == "under a minute"
    assert assistant.humanize_seconds(150) == "about 2 minutes"
    assert assistant.humanize_seconds(3900) == "about 1 h 5 min"


def test_gemini_is_skipped_without_a_key(monkeypatch):
    from app.services.llm.gemini import GeminiProvider

    monkeypatch.setattr(get_settings(), "gemini_api_key", None)
    assert not any(isinstance(p, GeminiProvider) for p in assistant._providers())
    monkeypatch.setattr(get_settings(), "gemini_api_key", "test-key")
    assert any(isinstance(p, GeminiProvider) for p in assistant._providers())
