"""Test fixtures.

The suite needs a real PostgreSQL database (JSONB, CHECK constraints, generated
tsvector columns). Point ``TEST_DATABASE_URL`` at a *dedicated* database: every
table in it is dropped and recreated. Without it, database tests are skipped.

The LLM is never called: extraction functions are replaced by fakes.
"""

from __future__ import annotations

import os

# Settings are read at import time, so configure the environment first.
os.environ["ENVIRONMENT"] = "test"
os.environ["JOBS_INLINE"] = "true"
os.environ["JWT_SECRET"] = "test-secret-not-for-production"
os.environ["ADMIN_JWT_SECRET"] = "test-admin-secret-not-for-production"
# fixed Fernet key for tests only (encrypts admin TOTP secrets)
os.environ["ADMIN_TOTP_ENCRYPTION_KEY"] = "q2gP0r3Hk3zQ0E0n3m1L9x8v7c6b5n4m3l2k1j0h9g8="
os.environ["ADMIN_REQUIRE_2FA"] = "true"  # tests of the "false" setting switch it per test
os.environ["SMTP_HOST"] = ""  # emails are logged, never sent
os.environ["GROQ_API_KEY"] = ""  # never call the real LLM from tests
os.environ["GROQ_API_KEYS"] = ""  # standby keys in .env stay out of tests too
os.environ["SEARCH_SOURCES"] = "wikipedia,hackernews,github"  # mocked per test; never the real APIs
os.environ["EMBEDDING_BACKEND"] = "hashing"  # no model download in tests
os.environ["RERANKER_ENABLED"] = "false"
os.environ["SCRAPER_MIN_DELAY_SECONDS"] = "0"
os.environ["SCRAPER_PLAYWRIGHT_ENABLED"] = "false"
os.environ["SEARCH_SOURCE_MAX_WAIT_SECONDS"] = "0"  # waits are mocked away, so never skip a source for one
os.environ["CRAWL_CACHE_TTL_HOURS"] = "0"  # fakes differ per test; the page-cache test turns it on

from tests.dotenv_values import load_test_database_url  # noqa: E402

TEST_DATABASE_URL = load_test_database_url()
if TEST_DATABASE_URL:
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core.rate_limit import auth_limiter, heavy_limiter  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.seed_data import seed_all  # noqa: E402
from app.db.session import get_db  # noqa: E402
import app.models  # noqa: E402,F401
from app.main import app  # noqa: E402
from app.schemas.nlp import (  # noqa: E402
    AnsweredQuestion,
    AutoSpec,
    IdeaClassification,
    RequirementItem,
    StructuredIdea,
    SuggestedRequirement,
)
from app.services.llm.base import LLMResult  # noqa: E402

EMBEDDINGS_FALLBACK = (
    "CREATE TABLE IF NOT EXISTS embeddings ("
    " chunk_id UUID PRIMARY KEY REFERENCES research_chunks (id) ON DELETE CASCADE,"
    " model_name TEXT NOT NULL, embedding REAL[] NOT NULL)"
)


@pytest.fixture(autouse=True)
def _no_api_waits(monkeypatch):
    """The discovery scraper spaces out API calls; tests use mocked transports, so skip the waits."""
    from app.services.research import sources

    sources.reset_politeness()
    monkeypatch.setattr(sources, "_sleep", lambda s: None)
    yield
    sources.reset_politeness()


@pytest.fixture(scope="session")
def engine():
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL is not set")
    eng = create_engine(TEST_DATABASE_URL, future=True)
    with eng.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS pgcrypto"))
        conn.execute(text("DROP TABLE IF EXISTS embeddings CASCADE"))
        Base.metadata.drop_all(conn)
        tables = [t for name, t in Base.metadata.tables.items() if name != "embeddings"]
        Base.metadata.create_all(conn, tables=tables)
        conn.execute(text(EMBEDDINGS_FALLBACK))
        seed_all(conn)
    yield eng
    with eng.begin() as conn:
        Base.metadata.drop_all(conn)
        conn.execute(text("DROP FUNCTION IF EXISTS audit_logs_append_only() CASCADE"))
    eng.dispose()


@pytest.fixture
def db_session(engine):
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = TestingSession()
    yield session
    session.close()
    names = ", ".join(t.name for t in reversed(Base.metadata.sorted_tables))
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
        seed_all(conn)  # roles, permissions, plans and settings are reference data


@pytest.fixture
def client(engine, db_session):
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def _get_db():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _get_db
    auth_limiter.reset()
    heavy_limiter.reset()
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    auth_limiter.reset()
    heavy_limiter.reset()


# ---------------------------------------------------------------- helpers


def register_and_login(client: TestClient, email: str, password: str = "password123") -> dict:
    r = client.post("/auth/register", json={"email": email, "password": password})
    assert r.status_code == 201, r.text
    r = client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def auth(client):
    return register_and_login(client, "alice@example.com")


@pytest.fixture
def other_auth(client):
    return register_and_login(client, "bob@example.com")


IDEA = (
    "An AI platform that helps university students find affordable tutors, "
    "with verified reviews and in-app scheduling."
)


@pytest.fixture
def project(client, auth):
    r = client.post(
        "/projects", json={"title": "Tutor finder", "idea_text": IDEA}, headers=auth
    )
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------- fake LLM


TOKENS = 100  # in + out tokens per fake call, 50 each


def _result() -> LLMResult:
    return LLMResult(text="{}", model="fake-model", tokens_in=TOKENS // 2, tokens_out=TOKENS // 2)


class FakeLLM:
    def __init__(self) -> None:
        self.requirements = [
            RequirementItem(req_type="functional", description="Students can search tutors by subject", priority="must"),
            RequirementItem(req_type="functional", description="Students can book a session", priority="must"),
            RequirementItem(req_type="non_functional", description="Search returns results within 2 seconds", priority="should"),
        ]
        self.suggestions = [
            SuggestedRequirement(
                req_type="assumption",
                description="Students pay $4 per month after a 14-day free trial",
                priority="should",
                addresses="How it makes money",
                rationale="Pricing drives the business model score.",
            ),
        ]
        self.fail_with: Exception | None = None
        self.spec_rows = 9
        self.autocomplete_inputs: list[str] = []
        self.autocomplete_context: list[dict] = []

    def classify(self, idea_text: str):
        if self.fail_with:
            raise self.fail_with
        return IdeaClassification(category="business", confidence="high", rationale="marketplace"), _result()

    def extract(self, idea_text: str, category: str):
        return (
            StructuredIdea(
                category=category,
                problem="Tutors are expensive and hard to vet",
                target_users=["university students"],
                key_features=["search", "reviews", "scheduling"],
            ),
            _result(),
        )

    def requirements_(self, idea_text: str, structured: dict | None = None):
        if self.fail_with:
            raise self.fail_with
        return list(self.requirements), _result()

    def autocomplete(self, idea_text: str, category: str, *, evidence: str = "", current_spec: str = "",
                     location: str = ""):
        if self.fail_with:
            raise self.fail_with
        self.autocomplete_inputs.append(idea_text)
        self.autocomplete_context.append({"evidence": evidence, "current_spec": current_spec, "location": location})
        rows = [
            RequirementItem(req_type="functional", description=f"Core journey {i}", priority="must")
            for i in range(self.spec_rows)
        ] + [
            RequirementItem(
                req_type="non_functional",
                description="Passwords are hashed and every request is authorised by role",
                priority="must",
                source="ai_suggestion",
            )
        ]
        return (
            AutoSpec(
                title="Campus Tutor Match",
                brief=f"{idea_text} It launches as a mobile-first web app at one university, "
                "takes a 10% commission per booked session and protects student data.",
                answers=[AnsweredQuestion(question="Who is it for?", answer="University students")],
                decisions=["Launch at one university first"],
                requirements=rows,
            ),
            _result(),
        )
    def suggest(self, idea_text: str, structured: dict | None, existing: list[str]):
        return list(self.suggestions), _result()


@pytest.fixture
def fake_llm(monkeypatch):
    from app.services.nlp import pipeline

    fake = FakeLLM()
    monkeypatch.setattr(pipeline, "classify_idea", fake.classify)
    monkeypatch.setattr(pipeline, "extract_idea", fake.extract)
    monkeypatch.setattr(pipeline, "extract_requirements", fake.requirements_)
    monkeypatch.setattr(pipeline, "autocomplete_spec", fake.autocomplete)
    monkeypatch.setattr(pipeline, "suggest_requirements", fake.suggest)
    return fake


@pytest.fixture(autouse=True)
def _no_open_web(monkeypatch):
    """Tests never reach Wikipedia, Hacker News or OpenStreetMap: the keyless discovery
    client answers 503, so callers fall back exactly as they do during an outage."""
    import httpx

    from app.services.research import openweb

    def offline_client() -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(503)))

    monkeypatch.setattr(openweb, "_client", offline_client)
