import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.api import advisor, auth, blueprint, evaluation, health, orchestration, places, projects, research, runs, versions
from app.api import account, assistant, platform, prompts, qa_agent, support
from app.config import check_jwt_secret, get_settings

settings = get_settings()

logging.basicConfig(level=settings.log_level)
check_jwt_secret(settings)

def fail_interrupted_runs() -> int:
    """With JOBS_INLINE the API process runs background analyses itself, so a run still
    marked queued/running at startup was cut off by a restart: mark it failed (finished work
    is kept) instead of leaving it "running" forever."""
    if not settings.jobs_inline:
        return 0  # Celery workers own their runs
    from sqlalchemy import update

    from app.db.session import SessionLocal
    from app.models.agent import AgentRun

    try:
        with SessionLocal() as db:
            result = db.execute(
                update(AgentRun)
                .where(AgentRun.status.in_(("queued", "running")))
                .values(status="failed", finished_at=datetime.now(timezone.utc),
                        error_message="Interrupted: the API restarted while this run was in progress. Run it again.")
            )
            db.commit()
            return result.rowcount or 0
    except Exception as exc:  # noqa: BLE001 - never block startup on this
        logging.getLogger(__name__).warning("could not check for interrupted runs: %s", exc)
        return 0


@asynccontextmanager
async def lifespan(_app: FastAPI):
    count = fail_interrupted_runs()
    if count:
        logging.getLogger(__name__).warning("marked %s interrupted run(s) as failed", count)
    yield


app = FastAPI(
    lifespan=lifespan,
    title="Ideaform API",
    version="0.5.0",
    description="AI idea analysis platform: provider-agnostic LLM, self-hosted scraper, own keyless web discovery over official open APIs.",
)

# JSON API responses: never rendered as a page, never framed, never sniffed as another type
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}
API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")  # Swagger UI loads its own scripts


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    if not request.url.path.startswith(DOCS_PATHS):
        response.headers.setdefault("Content-Security-Policy", API_CSP)
    if request.url.path.startswith(("/auth", "/projects", "/runs", "/geo", "/support", "/account", "/qa-agent")):
        response.headers.setdefault("Cache-Control", "no-store")  # private data: never cached
    return response


# blueprint sections, evaluations and project details are large JSON: compress them
app.add_middleware(GZipMiddleware, minimum_size=1024)

app.add_middleware(
    CORSMiddleware,
    # CORS_ORIGINS lists the web app's origins (e.g. https://app.ideaform.app). In development
    # loopback origins on any port are allowed too; production allows only the list.
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_origin_regex=None if settings.environment == "production" else r"^http://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(prompts.router)  # before /projects/{project_id}
app.include_router(projects.router)
app.include_router(versions.router)
app.include_router(places.router)
app.include_router(research.router)
app.include_router(evaluation.router)
app.include_router(advisor.router)
app.include_router(blueprint.router)
app.include_router(blueprint.artifacts_router)
app.include_router(orchestration.router)
app.include_router(runs.router)
app.include_router(support.router)
app.include_router(platform.router)
app.include_router(account.router)
app.include_router(assistant.router)  # project assistant for every signed-in owner
# off unless ENABLE_QA_AGENT=true: every /qa-agent route answers 404 then
app.include_router(qa_agent.router)


@app.get("/")
def root() -> dict[str, str]:
    return {"name": "Ideaform", "docs": "/docs", "health": "/health"}
