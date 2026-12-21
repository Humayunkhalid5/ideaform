# IdeaForm: project context

A briefing for anyone (person or coding agent) who picks up this project. It describes the
code as it is now (December 2026), which is in places newer than `docs/`. For depth, follow
the links into `README.md` and `docs/`.

## What IdeaForm is

IdeaForm turns a rough startup or software idea into an **evidence-backed evaluation** and a
**buildable blueprint**. A user types an idea. IdeaForm understands it, researches it on the open
web, scores it on six dimensions with cited evidence, suggests improvements, and generates a PRD,
architecture, database schema, API spec, roadmap and (for business ideas) a launch plan. Results
export to PDF, Word, Markdown or ZIP.

It is the semester AI Lab project (repo: https://github.com/Humayunkhalid5/ideaform). It is built
as a small SaaS: a product app for founders plus a separate Admin Portal for the IdeaForm team.

Key principles:
- **One LLM provider: Groq.** Fast tier `openai/gpt-oss-20b` for classification, triage and
  extraction; strong tier `openai/gpt-oss-120b` for evaluation, blueprints and verified extraction.
  Standby keys rotate in on 429 / daily limit / rejected key.
- **No paid search API.** IdeaForm's own scraper asks official open APIs (Wikipedia, Hacker News,
  GitHub, arXiv opt-in, Wikidata, OpenStreetMap) which pages to read, then crawls them under
  robots.txt. (Tavily was in the original plan; the current settings have no Tavily option.)
- **Nothing unverified reaches the user.** Extracted values need a verbatim quote that is really
  in the source (see "Grounded and verified extraction").
- **Map and places use free, keyless services** (Photon, Open-Meteo, Nominatim, Overpass, Wikidata,
  OpenStreetMap tiles).

## Tech stack

| Layer | Tech |
| --- | --- |
| Web app (`frontend/`) | Next.js 15 (App Router), React 19, TypeScript, Tailwind CSS 4, Leaflet, Recharts, Mermaid, react-markdown, lucide-react |
| Admin Portal web (`admin/`) | Next.js 15, React 19, Tailwind 4, Recharts |
| API (`backend/`) | Python 3.11+, FastAPI, Pydantic 2 / pydantic-settings, SQLAlchemy 2, Alembic, psycopg 3 |
| AI / agents | Groq (OpenAI-compatible API), LangGraph orchestration, local CPU embeddings (MiniLM or our own Word2Vec), cross-encoder reranker `ms-marco-MiniLM-L-6-v2` (enrichment step: `BAAI/bge-reranker-base`), rapidfuzz for quote checks |
| Scraping | httpx, trafilatura, Playwright (optional, JS pages), robots.txt guard, network guard, per-domain rate limits |
| Database | PostgreSQL 16 + pgvector `vector(384)` (falls back to `REAL[]` without pgvector on stock Windows PostgreSQL) |
| Jobs | Celery + Redis (Docker), or inline threads in the API with `JOBS_INLINE=true` (local Windows) |
| Live progress | Server-Sent Events (`GET /runs/{id}/stream`), no Redis pub/sub needed |
| QA | Playwright headless Chromium (QA & Status agent), pytest |
| Exports | ReportLab (PDF), python-docx (Word), Markdown, ZIP |
| Auth | JWT (python-jose), bcrypt; Admin Portal adds its own JWT secret, TOTP 2FA (pyotp, qrcode) and Fernet-encrypted secrets |

`server/` is a small, mostly unused Express + `pg` stub; the real backend is `backend/`.

## Folder structure

```
ideaform project/
├── backend/                 FastAPI app (venv: backend\.venv)
│   ├── app/
│   │   ├── main.py          product API (port 8000)
│   │   ├── admin_main.py    admin API (port 8001, routes under /admin/v1)
│   │   ├── config.py        all settings, read from repo-root .env then backend/.env (later wins)
│   │   ├── api/             routers: auth, projects, versions, places, research, evaluation,
│   │   │                    advisor, blueprint, orchestration, runs (+ SSE stream), support,
│   │   │                    platform, account, health, qa_agent
│   │   ├── admin/           admin API: api/ (auth, users, projects, tickets, team, platform,
│   │   │                    insights), core/ (deps, security, rate limit), services/, cli.py
│   │   ├── models/          SQLAlchemy models (user, project, research, evaluation, agent, scrape,
│   │   │                    search, admin, audit, billing, support, platform)
│   │   ├── schemas/         Pydantic request/response models
│   │   ├── services/
│   │   │   ├── llm/         Groq client (key rotation, concurrency cap), structured JSON + repair, cache
│   │   │   ├── nlp/         understanding: extraction, clarity, enrichment, autocomplete,
│   │   │   │                verified_extraction.py (grounded fact extraction into RAG)
│   │   │   ├── research/    Research Agent: planner, sources.py (open-API discovery), openweb, findings
│   │   │   ├── scrapers/    crawler, fetcher, robots guard, netguard, adapters, quality filter
│   │   │   ├── knowledge/   ingest, embeddings.py, word2vec.py, vector_store, retrieval (hybrid),
│   │   │   │                rerank, focus (requirement-focused RAG), grounding.py, loaders
│   │   │   ├── evaluation/  Evaluation Agent, evidence, improve loop, compare, plan advisor
│   │   │   ├── blueprint/   Product Design + Technical Architect agents, generators, render
│   │   │   ├── orchestrator/graph.py   LangGraph pipeline (the full "analyse" run)
│   │   │   ├── places/      geocoder, ecosystem (Overpass/Wikidata), classify, website, directory
│   │   │   ├── export/      PDF, Word, Markdown, diagrams, ZIP bundle
│   │   │   ├── run_events.py   live run events for the SSE stream
│   │   │   └── visual_qa.py    headless browser checks for the QA agent
│   │   ├── worker/          Celery app and tasks (incl. admin queue)
│   │   └── db/              session, base, seed data
│   ├── data/models/word2vec/   trained Word2Vec model (word2vec.npz + word2vec.json)
│   ├── data/exports/, data/qa_agent/   "download my data" ZIPs, QA reports
│   ├── migrations/versions/ Alembic 0001 … 0016 (0016 = source provenance)
│   └── tests/               pytest suite (LLM and HTTP faked)
├── frontend/                Next.js web app (port 3000)
│   ├── app/                 landing, login, register, reset-password, impersonate,
│   │   └── (app)/           dashboard, account, support, projects/new,
│   │                        projects/[id]/{understand, research, evaluation, blueprint, run,
│   │                        missing, compare, versions, documents, export}
│   ├── components/          areas/ (map), evaluation/, blueprint/, plan/, research/, run/, qa/, ui/, ...
│   └── lib/                 api.ts, types.ts, places.ts, idea.ts, saas.ts, use-run-stream.ts, qa-agent.ts
├── admin/                   Admin Portal web (port 3001): users, projects, runs, tickets, plans,
│                            knowledge, announcements, team/roles, audit, settings, system, account
├── docs/                    SRS, architecture, database_design, AI_DESIGN, implementation_plan,
│                            phase2–6 notes, admin_portal.md, areas_map.md, qa_agent.md,
│                            speed_and_streaming.md
├── scripts/                 run_local.ps1, dev_db.ps1, seed_kb/, train_word2vec.py, reembed_all.py,
│                            eval_retrieval.py, backup_db.ps1, enable_pgvector.py, blackbox tests
├── rag/                     curated knowledge notes (validation, competitors, MVP, risks, ...)
├── data/                    sample ideas, dataset catalogue, eval labels, scraped corpus
├── 10 sample datasets/      raw CSV datasets used to seed the knowledge base
├── Yelp-JSON/               Yelp dataset (large, local only)
├── design/stitch/           UI mockups
├── backups/                 pg_dump backups (local only)
├── DESIGN.md, UI_BUILD_GUIDE.md   UI rules (read before UI work)
├── CLAUDE.md, CONTRIBUTING.md, README.md, context.md (this file)
├── docker-compose.yml, Makefile, start_ideaform.cmd
└── .env (git-ignored) / .env.example
```

## Phases

The plan (`docs/implementation_plan.md`) was built in phases; each has its own notes in `docs/`.

| Phase | What it delivered | Notes |
| --- | --- | --- |
| 0. Setup | Repo, Docker Compose, `.env.example`, Groq model benchmark, sample ideas | `implementation_plan.md` |
| 1. Foundation | Models + migrations, auth (JWT), project CRUD and versions, Groq client behind `LLMProvider` with validated JSON and one repair call, category classification, idea and requirement extraction with a confirmation screen, background jobs and run status | `SRS.md`, `architecture.md` |
| 2. Intelligence | Ingestion and chunking (300 words / 40 overlap), embeddings + pgvector, KB-A/KB-B seeding, keyword search, hybrid retrieval with RRF + rerank, KB-C isolation, self-hosted scraper, Research Agent, uploads, labelled retrieval set | `phase2_intelligence.md` |
| 3. Evaluation | Six-dimension scoring with citations, claim labels, confidence, competitors, business model, risks, Devil's Advocate, improvements and alternatives, improvement loop, version compare | `phase3_evaluation.md` |
| 4. Blueprint | PRD, UI/UX concepts, architecture (Mermaid), DB schema, API spec, roadmap; per-section regenerate, edit and version history | `phase4_blueprint.md` |
| 5. Orchestration and export | LangGraph pipeline with evidence validation, `agent_runs` with tokens and timings, token/time budgets, LLM cache, PDF/Word/Markdown/ZIP export | `phase5_orchestration.md` |
| 6. Guided RAG | Technical vs non-technical mode (`projects.expertise`), auto-completed spec, self-improving analysis, requirement-focused RAG, research findings become requirements, startup launch plan, keyless discovery, knowledge enrichment | `phase6_guided_rag.md` |

Work added after Phase 6 (not a numbered phase): location map and area chips, SaaS accounts and
the Admin Portal, the from-scratch Word2Vec embeddings, grounded and verified extraction, faster
runs with SSE streaming, and the QA & Status agent. Each is described below.

## Key features and pipelines

### 1. Idea intake and understanding
`POST /projects` saves the project and version 1. `POST /projects/{id}/understand` classifies the
idea and extracts problem, users, features, technologies and requirement candidates
(`services/nlp/`). Technical users confirm or edit requirements; for non-technical users IdeaForm
writes them (`nlp/autocomplete.py`). Ideas are versioned (`/projects/{id}/versions`, restore an
earlier one).

### 2. Research (Research Agent)
Plans 4–8 queries, asks open APIs for candidate URLs (`services/research/sources.py`), crawls
permitted pages with the self-hosted scraper (robots.txt, per-domain delays, 6 s page budget,
24 h crawl cache, provenance log), and stores them in the project's knowledge base (KB-C).
Findings are turned into requirements (`research/findings.py`). After a full research run,
verified fact extraction adds extra KB-C chunks (see below). Users can upload PDF/DOCX/TXT/MD
(max 10 MB).

### 3. Knowledge engine (RAG)
Three knowledge bases: **KB-A / KB-B** (shared, seeded from `rag/`, datasets and collected
sources via `scripts/seed_kb/`) and **KB-C** (per project, private). Chunks of 300 words /
40 overlap, embeddings (below), hybrid search (semantic + keyword with RRF, filters, max 3 per
source, cross-encoder rerank), plus requirement-focused retrieval (`knowledge/focus.py`).

### 4. Embedding backends: MiniLM and our own Word2Vec (Word2Vec is active)
`EMBEDDING_BACKEND` picks the model (`knowledge/embeddings.py`); every backend gives 384-d
vectors, so the `embeddings` column never changes.

| Backend | What it is |
| --- | --- |
| `sentence-transformers` | Pretrained `all-MiniLM-L6-v2` (Hugging Face, CPU). The code default. |
| `word2vec` | **Currently set in `.env`.** Skip-gram with negative sampling written from scratch in NumPy (`knowledge/word2vec.py`, maths in its docstring and `docs/AI_DESIGN.md` §3.4). Text vectors are SIF-weighted averages with the common component removed, then unit-normalised. |
| `hashing` | Deterministic feature hashing, for tests only. |

- Training: `backend\.venv\Scripts\python scripts\train_word2vec.py` reads KB-A + KB-B chunks
  only (never KB-C) and writes `word2vec.npz` + `word2vec.json` to `WORD2VEC_MODEL_PATH`
  (default `backend/data/models/word2vec`). The current model is
  `word2vec-scratch-384-b97420d889c1`: 13,238-word vocabulary, 5,672 texts, ~714k tokens,
  15 epochs (window 5, 5 negatives), trained on 2026-12-20 in about 40 minutes.
- Each stored vector keeps its `model_name`; `semantic_search()` only compares vectors of the
  active model and logs a warning about others. After switching backend or retraining: stop the
  API and workers, back up (`scripts/backup_db.ps1`), then run `scripts/reembed_all.py`
  (`--dry-run` first; one transaction). Switching back and re-running restores MiniLM.
- Benchmark (`AI_DESIGN.md` §3.4, hybrid + rerank): MiniLM MRR 0.950 / R@10 0.841, Word2Vec
  MRR 0.875 / R@10 0.759. MiniLM is stronger; Word2Vec is ours end to end.
- `EMBEDDING_CHUNK_HEADER` (off) would embed a `[Category | Location | Entity | Source]` line;
  with Word2Vec it raised MRR but lowered recall@10. The reranker is pretrained either way
  (`RERANKER_ENABLED=false` turns it off).

### 5. Grounded and verified extraction
Two layers that keep model output tied to real source text.

**Grounding (`knowledge/grounding.py`)**, deterministic, runs after any extraction:
1. Verify: the quote must appear in the source. Both sides are normalised (Unicode, case,
   quotes and dashes, Markdown noise, whitespace) and compared with rapidfuzz `partial_ratio`;
   `GROUNDING_MIN_SCORE` (88) or more passes. Quotes under 12 characters must match exactly.
2. Abstain: a field whose quote fails, or whose value is not in its own quote, is set to `None`
   and logged; a record with no verified field is dropped.
3. Normalise and deduplicate: canonical URLs, phones, names, locations; records about the same
   entity are merged, keeping the best-verified one.
`GroundedValue` / `ground_model` apply the same rules to Pydantic schemas a model fills.

**Verified extraction (`nlp/verified_extraction.py`)**, after each full research run, up to
`VERIFIED_EXTRACTION_MAX_PAGES` pages:
1. Select (fast tier): which passages state concrete, checkable facts.
2. Extract (strong tier): a strict `ClaimList` schema; every claim has `value` (or `null`), a
   verbatim `evidence_quote`, `source_url` and `confidence`. Invalid JSON gets one repair call.
3. Verify (no model): quote in the passages, value in the quote, entity named on the page,
   confidence at least `VERIFIED_EXTRACTION_MIN_CONFIDENCE`. Values, units, money and dates are
   normalised in Python; `source_url` is always the page's own address.
4. Ingest: each verified claim becomes a short KB-C chunk of that page, embedded with the active
   model. A SHA-256 fingerprint of (entity, field, value, url) prevents duplicates on re-runs.
Retrieval is unchanged: the fact chunks sit in the same tables with the same isolation columns.

### 6. Evaluation and improvement loop
The Evaluation Agent scores **six dimensions** with cited evidence, claim labels and confidence,
plus risks, a Devil's Advocate, improvements, alternatives, competitors and business model.
`/improve` applies accepted suggestions to build the next version and re-evaluates; `/compare`
shows per-dimension score changes. Non-technical projects auto-improve during a full run
(`AUTO_IMPROVE_*`).

### 7. Blueprint
Product Design and Technical Architect agents generate PRD, UI/UX concepts, architecture
(Mermaid), ER diagram, API spec and roadmap, plus a startup launch plan for business projects.
Each section can be regenerated or edited and keeps its own version history.

### 8. Orchestration (full analysis)
`POST /projects/{id}/analyse` runs the LangGraph pipeline in the background
(`services/orchestrator/graph.py`): understanding → first sources (quick research) → research →
knowledge insights → preliminary evaluation → evaluation → evidence validation → improvement
(non-technical) → business → product design → technical architect → documentation. With
`ANALYSIS_LIVE_PREVIEW` a small research pass and a quick evaluation run early so every tab fills
in during the run. Budgets: `ANALYSIS_TOKEN_BUDGET`, `ANALYSIS_MAX_SECONDS`. Groq calls in flight
are capped by `LLM_MAX_CONCURRENCY`. Interrupted inline runs are marked failed on API restart.

### 9. Live progress: SSE streaming
`GET /runs/{run_id}/stream` (owner only) is a Server-Sent Events stream (`api/runs.py`,
`services/run_events.py`, `docs/speed_and_streaming.md`).
- The orchestrator mirrors its state on the run row after every step change and calls
  `run_events.notify(run_id)`. With `JOBS_INLINE=true` that wakes open streams in the same
  process at once; with Celery the stream re-reads the row every second. No Redis pub/sub.
- Events: `progress` (phase, step, status, `progress_pct`, message, `partial_payload`,
  `elapsed_ms`), `snapshot`, `heartbeat` (after 10 s of silence) and `end`.
- Web app: `lib/use-run-stream.ts` reads the stream with `fetch` (so the Authorization header is
  sent; `EventSource` can't), falls back to polling `GET /runs/{id}` every 2.5 s and reconnects
  with backoff. `components/run/PipelineLiveTracker.tsx` shows the four phases (Understand,
  Research, Evaluate, Blueprint), progress bar, result cards and an activity feed.
- `GET /runs/{run_id}` stays as the polling fallback and shows every step, tokens and errors.

### 10. Export
`POST /projects/{id}/export?format=pdf|docx|md|zip`.

### 11. Location: autocomplete, area chips and the ecosystem map
In the Understanding tab's Location section (`docs/areas_map.md`): Photon autocomplete with
Open-Meteo fallback, Nominatim only for finished searches and reverse geocoding, up to 6 area
chips per project (`projects.areas`, the first is the main location), places around an area from
Overpass + Wikidata classified by rules, optional reading of places' own websites under
robots.txt, and a Leaflet map with OpenStreetMap tiles. A listing needs a name, an address and a
quoted proof URL; no model writes listings. Limits: 1 Nominatim request/second, one Overpass
query at a time.

### 12. SaaS accounts and the Admin Portal
Product side: user accounts, plans and daily token quotas (`DAILY_TOKEN_LIMIT_PER_USER`, 429 when
spent), support tickets, announcements, "download my data", account deletion.

The Admin Portal (`docs/admin_portal.md`) is a separate app for the IdeaForm team:
- **Admin API** `backend/app/admin_main.py` on :8001, everything under `/admin/v1`, its own
  secret (`ADMIN_JWT_SECRET`, must differ from `JWT_SECRET`), token audience, cookies, CORS and
  rate limits. It refuses to start without its secrets. The product API never imports `app.admin`.
- **Admin web** `admin/` on :3001: dashboard, users, projects, runs, tickets, plans, knowledge,
  announcements, team and roles, audit log, settings, system health, account; `noindex`
  everywhere.
- Security: RBAC roles, TOTP 2FA (`ADMIN_REQUIRE_2FA`, on by default only in production),
  lockout after failed sign-ins, re-auth for sensitive actions, invite links, user impersonation
  (15 min), audit logs.
- Jobs: Celery queue `admin`, or inline threads with `JOBS_INLINE=true`.
- CLI (from `backend/`): `.venv\Scripts\python -m app.admin.cli create-superadmin --email <email>`
  (prints a one-time setup link), `list-admins`, `nightly`.

### 13. QA & Status agent
An admin-only floating panel in the web app backed by `/qa-agent` (`api/qa_agent.py`,
`services/visual_qa.py`, `docs/qa_agent.md`). Off by default: with `ENABLE_QA_AGENT=false` every
route answers 404. Allowed for emails in `QA_AGENT_ADMIN_EMAILS` or with an active admin account.
- `GET /qa-agent/status[?probe_llm=true]`: API latency, database, vector store type, job mode,
  Groq models and 429s, token budget, runs of the last 24 h, active runs, failures, slowest steps.
- `POST /qa-agent/visual-test` then `GET /qa-agent/visual-test/{id}`: headless Chromium in a
  child process walks sign-in, dashboard, new project and optionally Understanding and Research,
  at 1440×900 and 390×844, recording screenshots, console errors, HTTP ≥ 400 and layout problems.
  It uses a throw-away `[QA_TEST]` user that is deleted (with everything it made) at the end.
- `POST /qa-agent/analyze-fix`: sends a failed step to Groq's strong tier and returns root cause,
  severity, improvements and a suggested patch. It never writes files.
- Setup once: `cd backend; .venv\Scripts\python -m playwright install chromium`. The panel also
  needs `NEXT_PUBLIC_ENABLE_QA_AGENT=true` in `frontend/.env.local` (read at build time).

## How to run and stop it

### Addresses

| Part | Address |
| --- | --- |
| Web app | http://localhost:3000 |
| API | http://localhost:8000 (`/docs`, `/health`, `/health/ready`) |
| Admin Portal | http://localhost:3001 |
| Admin API | http://localhost:8001 (`/health`, `/admin/docs` outside production) |
| PostgreSQL | whatever `DATABASE_URL` in `.env` points at (see below) |

### Local on Windows (no Docker): current setup

The Python venv is **`backend\.venv`**. `.env` has `JOBS_INLINE=true`, so Redis and Celery are
not needed. The current `.env` points `DATABASE_URL` at the installed PostgreSQL on
`localhost:5432`.

Start each part in its own terminal:

```powershell
# 1. API (applies migrations first)
cd backend
.venv\Scripts\alembic upgrade head
.venv\Scripts\python -m uvicorn app.main:app --reload --port 8000

# 2. Web app
cd frontend
npm install        # first time only
npm run dev

# 3. Admin API (needs ADMIN_JWT_SECRET and ADMIN_TOTP_ENCRYPTION_KEY in .env)
cd backend
.venv\Scripts\python -m uvicorn app.admin_main:app --reload --port 8001

# 4. Admin Portal web
cd admin
npm install        # first time only
npm run dev
```

**Stop:** press `Ctrl+C` in each terminal (or close the window). If a port stays busy, find
the process with `Get-NetTCPConnection -LocalPort 8000 -State Listen` and stop it with
`Stop-Process -Id <OwningProcess>` (same for 3000, 8001, 3001). Stopping the API mid-run marks
that analysis run as failed on the next start (with `JOBS_INLINE=true`).

**One-command alternative:** `start_ideaform.cmd` or
`powershell -ExecutionPolicy Bypass -File scripts\run_local.ps1` opens four windows ("IdeaForm
API", "IdeaForm web", "IdeaForm Admin API", "IdeaForm Admin web"), runs migrations and clears
`frontend\.next`. Stop with `scripts\run_local.ps1 -Stop` (stops its database) and close the
four windows. Two caveats before using it:
- It looks for the venv at the repo root (`.venv\`), not `backend\.venv`, so on this PC it would
  create a second venv and reinstall everything.
- It starts its **own private PostgreSQL on port 5434** (`scripts\dev_db.ps1`, data in
  `.pgdata\`) and expects `DATABASE_URL=...@localhost:5434/ideaform`, while the current `.env`
  uses the 5432 server. Pick one setup and keep `.env` in step.

### Docker

```bash
cp .env.example .env            # fill in the required secrets
docker compose up -d --build    # db, redis, api, worker, web, admin-api, admin-web, admin-worker
docker compose exec api alembic upgrade head
curl -fsS localhost:8000/health/ready
docker compose down             # stop
```

`make up`, `make down`, `make migrate`, `make health`, `make logs` wrap these.

### Checks

- Backend tests: `cd backend; .venv\Scripts\python -m pytest` (needs a disposable
  `TEST_DATABASE_URL`; every table in it is dropped). Tests fake the LLM and all HTTP.
- Frontend: `cd frontend; npx tsc --noEmit; npm run build`
- Retrieval benchmark: `backend\.venv\Scripts\python scripts\eval_retrieval.py`
- Black-box API test: `backend\.venv\Scripts\python scripts\blackbox_api_test.py`

## Environment flags (names only; never commit values)

All live in the repo-root `.env` (git-ignored; `backend/.env` can override). `.env.example`
lists them with comments. Flags marked "required" stop the matching API from starting.

**Core:** `ENVIRONMENT` (development / test / production), `DATABASE_URL`, `REDIS_URL`,
`JWT_SECRET` (required, 32+ chars), `JWT_ACCESS_TOKEN_MINUTES`, `LOG_LEVEL`, `JOBS_INLINE`,
`TEST_DATABASE_URL`

**LLM:** `GROQ_API_KEY` (required for any model call), `GROQ_API_KEYS` (standby keys),
`GROQ_BASE_URL`, `LLM_MODEL_FAST`, `LLM_MODEL_STRONG`, `LLM_CONTEXT_WINDOW`,
`LLM_MAX_CONCURRENCY`, `LLM_REQUEST_TIMEOUT`, `LLM_TEMPERATURE`, `LLM_MAX_TOKENS`,
`LLM_CACHE_ENABLED`, `LLM_CACHE_TTL_HOURS`

**Embeddings and retrieval:** `EMBEDDING_BACKEND` (`sentence-transformers` | `word2vec` |
`hashing`), `WORD2VEC_MODEL_PATH`, `EMBEDDING_MODEL`, `EMBEDDING_CHUNK_HEADER`, `HF_HOME`,
`RERANKER_ENABLED`, `RERANKER_MODEL`, `ENRICHMENT_RERANKER_MODEL`, `CHUNK_WORDS`,
`CHUNK_OVERLAP_WORDS`, `RETRIEVAL_SEMANTIC_K`, `RETRIEVAL_KEYWORD_K`, `RETRIEVAL_RERANK_K`,
`RETRIEVAL_FINAL_K`, `RETRIEVAL_MAX_PER_SOURCE`, `MAX_UPLOAD_BYTES`

**Grounding and verified extraction:** `GROUNDING_MIN_SCORE`, `VERIFIED_EXTRACTION_ENABLED`,
`VERIFIED_EXTRACTION_MAX_PAGES`, `VERIFIED_EXTRACTION_MIN_CONFIDENCE`

**Discovery:** `SEARCH_SOURCES`, `SEARCH_MAX_RESULTS`, `SEARCH_RESULTS_PER_RUN`,
`SEARCH_CACHE_TTL_HOURS`, `SEARCH_SOURCE_TIMEOUT_SECONDS`, `SEARCH_SOURCE_MAX_WAIT_SECONDS`,
`SEARCH_SOURCE_MAX_COOLDOWN_SECONDS`, `SEC_CONTACT_EMAIL`

**Scraper:** `SCRAPER_USER_AGENT`, `SCRAPER_CONTACT`, `SCRAPER_RESPECT_ROBOTS`,
`SCRAPER_MIN_DELAY_SECONDS`, `SCRAPER_DOMAIN_DELAYS`, `SCRAPER_MAX_PAGES_PER_RUN`,
`SCRAPER_MAX_BYTES_PER_PAGE`, `SCRAPER_PLAYWRIGHT_ENABLED`, `SCRAPER_TIMEOUT_SECONDS`,
`SCRAPER_PAGE_BUDGET_SECONDS`, `SCRAPER_MAX_DOMAIN_WAIT_SECONDS`, `SCRAPER_MIN_WORDS`,
`SCRAPER_MAX_LINK_DENSITY`, `CRAWL_CACHE_TTL_HOURS`

**Research and analysis budgets:** `RESEARCH_MIN_QUERIES`, `RESEARCH_MAX_QUERIES`,
`RESEARCH_MAX_SECONDS`, `ANALYSIS_LIVE_PREVIEW`, `RESEARCH_QUICK_QUERIES`,
`RESEARCH_QUICK_PAGES`, `RESEARCH_QUICK_SECONDS`, `ANALYSIS_TOKEN_BUDGET`,
`ANALYSIS_MAX_SECONDS`

**Auto-improve and limits:** `AUTO_IMPROVE_ROUNDS`, `AUTO_IMPROVE_TARGET_SCORE`,
`AUTO_IMPROVE_MIN_GAIN`, `AUTO_IMPROVE_TOKEN_BUDGET`, `AUTO_IMPROVE_MAX_SECONDS`,
`DAILY_TOKEN_LIMIT_PER_USER`, `AUTH_RATE_LIMIT_ATTEMPTS`, `AUTH_RATE_LIMIT_WINDOW_SECONDS`

**SaaS and Admin Portal:** `APP_URL`, `CORS_ORIGINS`, `ADMIN_URL`, `ADMIN_API_URL`,
`ADMIN_CORS_ORIGINS`, `MAIN_API_INTERNAL_URL`, `ADMIN_JWT_SECRET` (required for the admin API,
32+ chars, not equal to `JWT_SECRET`), `ADMIN_TOTP_ENCRYPTION_KEY` (required for the admin API,
Fernet key), `ADMIN_REQUIRE_2FA`, `ADMIN_COOKIE_DOMAIN`, `ADMIN_ACCESS_TOKEN_MINUTES`,
`ADMIN_REFRESH_TOKEN_HOURS`, `DATA_EXPORT_DIR`

**QA & Status agent:** `ENABLE_QA_AGENT`, `QA_AGENT_ADMIN_EMAILS`, `QA_AGENT_WEB_URL`,
`QA_AGENT_API_URL`, `QA_AGENT_TIMEOUT_SECONDS`, `PLAYWRIGHT_BROWSERS_PATH`; frontend
`NEXT_PUBLIC_ENABLE_QA_AGENT` (in `frontend/.env.local`)

**Email:** `SMTP_HOST` (empty: emails go to the API log), `SMTP_PORT`, `SMTP_USER`,
`SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS`

**Frontend (set by compose / Next.js):** `NEXT_PUBLIC_API_URL`, `NEXT_PUBLIC_ADMIN_API_URL`

**Current local `.env` (non-secret flags):** `ENVIRONMENT=development`, `JOBS_INLINE=true`,
`EMBEDDING_BACKEND=word2vec`, `ADMIN_REQUIRE_2FA=false`; `DATABASE_URL` points at
`localhost:5432`. `TAVILY_API_KEY` is still in `.env`, but `config.py` has no setting for it, so it is ignored.

## Branches

| Branch | Owner / purpose |
| --- | --- |
| `main` | Stable branch of the shared repo |
| `saba-module` | Saba's module work |
| `Hamza` | Hamza's branch (git user `242712-ai`) |

`CONTRIBUTING.md` also describes a `dev` integration branch and `feature/<name>` / `fix/<name>`
branches. Commit style: `<type>: <summary>` with type `feat|fix|docs|refactor|test|chore`.

## Rules worth remembering

- UI work: read `DESIGN.md` first and use the `ideaform-ui-taste` skill; never show phase or
  release status in the UI.
- `GROQ_API_KEY` and every other secret is never logged, returned or committed. The API refuses
  to start with a weak `JWT_SECRET`, the admin API without its own secrets (except
  `ENVIRONMENT=test`).
- Tests fake the LLM and all HTTP; they never use the Groq key.
- After changing `EMBEDDING_BACKEND`, retraining Word2Vec or toggling `EMBEDDING_CHUNK_HEADER`,
  run `scripts/reembed_all.py`, or semantic search ignores the old vectors.
- KB-C (user data) is never used to train Word2Vec and is isolated per user and project.
- Design docs: `docs/SRS.md`, `docs/architecture.md`, `docs/database_design.md`,
  `docs/AI_DESIGN.md`, `docs/implementation_plan.md`, `docs/phase*.md`, `docs/admin_portal.md`,
  `docs/qa_agent.md`, `docs/speed_and_streaming.md`.
