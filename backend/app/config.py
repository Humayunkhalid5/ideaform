from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # repo-root .env first, then backend/.env (later files win)
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    # core
    environment: str = "development"  # development | test | production
    database_url: str = "postgresql+psycopg://ideaform:ideaform@db:5432/ideaform"
    redis_url: str = "redis://redis:6379/0"
    jwt_secret: str = "change-me-in-production"
    jwt_access_token_minutes: int = 60
    log_level: str = "INFO"
    # true: run extraction jobs inside the API request instead of Celery
    # (handy on Windows without Redis/a worker; the compose stack leaves it false)
    jobs_inline: bool = False

    # llm provider: hosted Groq API
    groq_api_key: str | None = None
    # standby keys, comma separated: when one is rate limited, hits its daily limit or is
    # rejected (401/402/403), the next is used
    groq_api_keys: str | None = None
    groq_base_url: str = "https://api.groq.com/openai/v1"
    # second provider (Google Gemini): the project assistant falls back to it when Groq fails,
    # or uses it first with ASSISTANT_PROVIDER=gemini. Off while GEMINI_API_KEY is empty.
    gemini_api_key: str | None = None
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    gemini_model_fast: str = "gemini-3.6-flash"
    gemini_model_strong: str = "gemini-3.6-flash"
    llm_model_fast: str = "openai/gpt-oss-20b"
    llm_model_strong: str = "openai/gpt-oss-120b"
    llm_context_window: int = 8192
    # calls to Groq that may be in flight at once; parallel steps share the per-minute budget,
    # so a burst is capped here instead of tripping the rate limit
    llm_max_concurrency: int = 4
    llm_request_timeout: int = 180
    llm_temperature: float = 0.2
    llm_max_tokens: int = 4096
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    # the enrichment step reranks ~30 candidates once per run, so it can afford a larger model;
    # falls back to RERANKER_MODEL when this one cannot be loaded
    enrichment_reranker_model: str = "BAAI/bge-reranker-base"

    # live discovery: IdeaForm's own scraper over official, keyless APIs (research.sources)
    search_sources: str = "wikipedia,hackernews,github"  # comma-separated; "arxiv" can be added
    search_max_results: int = 10  # candidate pages per research query
    search_results_per_run: int = 40  # candidate pages per research run
    search_cache_ttl_hours: int = 168

    # knowledge engine (Phase 2)
    # sentence-transformers | word2vec (trained from scratch) | hashing (tests)
    embedding_backend: str = "sentence-transformers"
    # folder of the model written by scripts/train_word2vec.py; relative to backend/
    word2vec_model_path: str = "data/models/word2vec"
    hf_home: str | None = None  # where Hugging Face models are cached (default ~/.cache)
    reranker_enabled: bool = True
    chunk_words: int = 300
    # embed each chunk with a [Category | Location | Entity | Source] line (stored text unchanged);
    # after changing it run scripts/reembed_all.py so every vector is built the same way
    embedding_chunk_header: bool = False  # benchmarked: MRR up, recall@10 down with word2vec
    chunk_overlap_words: int = 40
    retrieval_semantic_k: int = 30
    retrieval_keyword_k: int = 30
    retrieval_rerank_k: int = 20
    retrieval_final_k: int = 8
    retrieval_max_per_source: int = 3
    research_min_queries: int = 4
    research_max_queries: int = 8
    research_max_seconds: int = 600
    # live analysis: a first, small research pass runs while the idea is being understood, and
    # a quick preliminary evaluation runs while the full research works, so every tab fills in
    # during the run instead of waiting for the step before it (orchestrator.graph)
    analysis_live_preview: bool = True
    research_quick_queries: int = 3
    research_quick_pages: int = 10
    research_quick_seconds: int = 75
    max_upload_bytes: int = 10_000_000
    sec_contact_email: str | None = None  # SEC EDGAR requires a real contact in the User-Agent

    # scraper
    scraper_user_agent: str = "IdeaformBot/1.0 (educational research crawler; respects robots.txt)"
    scraper_respect_robots: bool = True
    scraper_min_delay_seconds: float = 2.0
    # sites that publish a higher allowed request rate (Wikimedia: no fixed limit for reads at a
    # modest, serial rate); robots.txt Crawl-delay still wins when it is longer
    scraper_domain_delays: str = "wikipedia.org=1,wikimedia.org=1"
    scraper_max_pages_per_run: int = 40
    scraper_max_bytes_per_page: int = 2_000_000
    scraper_playwright_enabled: bool = True  # used only when playwright is installed
    scraper_min_words: int = 120
    scraper_max_link_density: float = 0.5  # pages whose text is mostly link anchors are rejected
    # rapidfuzz partial_ratio (0-100) a verbatim evidence quote needs against its source
    grounding_min_score: float = 88.0
    # verified fact extraction after each full research run (nlp.verified_extraction)
    verified_extraction_enabled: bool = True
    verified_extraction_max_pages: int = 4  # two Groq calls per page
    verified_extraction_min_confidence: float = 0.5
    # contact (email or URL) appended to the User-Agent; Wikimedia and SEC require one
    scraper_contact: str | None = None

    @property
    def crawler_user_agent(self) -> str:
        if self.scraper_contact and self.scraper_contact not in self.scraper_user_agent:
            return f"{self.scraper_user_agent} contact: {self.scraper_contact}"
        return self.scraper_user_agent
    scraper_timeout_seconds: int = 20
    # wall-clock budget for one page over all its attempts (0 = none); one slow site never holds the crawl
    scraper_page_budget_seconds: float = 6.0
    # a page whose site only allows its next request later than this (robots.txt Crawl-delay) is skipped
    # instead of waited for (0 = always wait)
    scraper_max_domain_wait_seconds: float = 10.0
    # a discovery API (Wikipedia, HN, GitHub, arXiv) that has not answered by then is left out of that query
    search_source_timeout_seconds: float = 5.0
    # longest a source may wait for its own rate-limit slot (GitHub: one search per 6.5 s) before
    # it is left out of that query instead of holding the whole discovery step
    search_source_max_wait_seconds: float = 7.0
    # a source that answered 429 with a pause up to this long is waited for and asked once more
    search_source_max_cooldown_seconds: float = 15.0
    # pages read by the crawler are kept this long, so re-runs and new versions skip the download
    crawl_cache_ttl_hours: int = 24

    # Phase 5: cost controls and orchestration budgets
    llm_cache_enabled: bool = True  # cache extraction replies by content hash
    llm_cache_ttl_hours: int = 720
    analysis_token_budget: int = 150_000  # per full-analysis run; later agents are skipped past it
    analysis_max_seconds: int = 1_500  # per full-analysis run (wall clock)
    # non-technical projects: IdeaForm applies its own improvement plan and re-evaluates
    # (NLP + RAG) up to this many rounds, with its own extra budget on top of the above
    auto_improve_rounds: int = 2
    auto_improve_target_score: int = 80  # stop once the overall score reaches this
    auto_improve_min_gain: int = 2  # stop when a round gains less than this
    auto_improve_token_budget: int = 120_000
    auto_improve_max_seconds: int = 900

    # limits
    daily_token_limit_per_user: int = 200_000
    auth_rate_limit_attempts: int = 10  # per client IP per window, login and register
    auth_rate_limit_window_seconds: int = 60

    # SaaS: web origins allowed to call the product API (comma separated). Loopback on any
    # port is always allowed in development.
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    app_url: str = "http://localhost:3000"  # e.g. https://app.ideaform.app
    data_export_dir: str = "data/exports"  # "Download my data" ZIPs, kept 7 days

    # Admin portal (separate API on :8001, separate web app on :3001)
    admin_jwt_secret: str = "change-me-admin-secret"
    # Fernet key that encrypts admin TOTP secrets at rest
    admin_totp_encryption_key: str | None = None
    admin_cors_origins: str = "http://localhost:3001,http://127.0.0.1:3001"
    admin_url: str = "http://localhost:3001"  # e.g. https://admin.ideaform.app
    admin_api_url: str = "http://localhost:8001"  # e.g. https://admin-api.ideaform.app
    # how the admin API reaches the product API for its health check (compose: http://api:8000)
    main_api_internal_url: str = "http://localhost:8000"
    # production: ".ideaform.app" so the admin web (admin.) can see the session marker cookie
    # set by the admin API (admin-api.); leave empty on localhost
    admin_cookie_domain: str | None = None
    admin_access_token_minutes: int = 15
    admin_refresh_token_hours: int = 12
    admin_reauth_minutes: int = 10
    # Two-step sign-in (authenticator code) for admins. Leave unset to have it on in production
    # and off elsewhere; "false" means email and password only, and sensitive actions ask for
    # the password again instead of a code.
    admin_require_2fa: bool | None = None
    admin_login_rate_limit: int = 10  # attempts per IP per minute
    admin_lockout_attempts: int = 5
    admin_lockout_minutes: int = 15
    admin_invite_hours: int = 48
    impersonation_minutes: int = 15

    # QA & Status agent (/qa-agent): off by default; every route answers 404 while it is off.
    # Allowed for product users whose email is listed here or who have an active admin
    # portal account with the same email.
    # project assistant: any signed-in user asks short questions about their own project
    enable_project_assistant: bool = True
    assistant_provider: str = "groq"  # which provider answers first: groq or gemini
    assistant_max_questions_per_hour: int = 30
    enable_qa_agent: bool = False
    qa_agent_admin_emails: str = ""
    qa_agent_web_url: str = "http://localhost:3000"  # what the visual test opens
    qa_agent_api_url: str = "http://localhost:8000"  # how the visual test calls this API
    qa_agent_timeout_seconds: int = 900  # the whole visual test run, then it is stopped
    qa_agent_report_dir: str = "data/qa_agent"  # reports of visual runs, relative to backend/
    # where `playwright install chromium` put the browser, when not the default folder
    playwright_browsers_path: str | None = None

    # outgoing email (generic SMTP). Without SMTP_HOST, emails are written to the log instead.
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str = "IdeaForm <no-reply@ideaform.app>"
    smtp_starttls: bool = True

    @property
    def cookie_secure(self) -> bool:
        return self.environment == "production"

    @property
    def admin_2fa_required(self) -> bool:
        if self.admin_require_2fa is None:
            return self.environment == "production"
        return self.admin_require_2fa


INSECURE_JWT_SECRETS = {"", "change-me-in-production", "changeme", "secret"}
MIN_JWT_SECRET_LENGTH = 32


def check_jwt_secret(settings: Settings) -> None:
    """Refuse to start with a placeholder or short JWT secret.

    Only ``ENVIRONMENT=test`` is exempt, so the test suite can use a fixed key.
    """
    if settings.environment == "test":
        return
    secret = settings.jwt_secret or ""
    if secret in INSECURE_JWT_SECRETS or len(secret) < MIN_JWT_SECRET_LENGTH:
        raise RuntimeError(
            "JWT_SECRET is missing, a placeholder, or shorter than "
            f"{MIN_JWT_SECRET_LENGTH} characters. Generate one with "
            '`python -c "import secrets; print(secrets.token_urlsafe(48))"` '
            "and put it in .env."
        )


def check_admin_secrets(settings: Settings) -> None:
    """The admin API refuses to start without its own strong secrets."""
    if settings.environment == "test":
        return
    secret = settings.admin_jwt_secret or ""
    if secret in INSECURE_JWT_SECRETS or secret == "change-me-admin-secret" or len(secret) < MIN_JWT_SECRET_LENGTH:
        raise RuntimeError(
            "ADMIN_JWT_SECRET is missing, a placeholder, or shorter than "
            f"{MIN_JWT_SECRET_LENGTH} characters. It must differ from JWT_SECRET. Generate one with "
            '`python -c "import secrets; print(secrets.token_urlsafe(48))"` and put it in .env.'
        )
    if secret == settings.jwt_secret:
        raise RuntimeError("ADMIN_JWT_SECRET must not be the same as JWT_SECRET.")
    if not settings.admin_totp_encryption_key:
        raise RuntimeError(
            "ADMIN_TOTP_ENCRYPTION_KEY is missing. Generate one with "
            '`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.'
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
