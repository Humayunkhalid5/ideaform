# IdeaForm: project context

A one-page briefing for anyone (person or coding agent) picking up this project.
For depth, follow the links into `README.md` and `docs/`.

## What IdeaForm is

IdeaForm turns a rough startup or software idea into an **evidence-backed evaluation** and a
**buildable blueprint**. A user types an idea; IdeaForm understands it, researches it on the open
web, scores it on six dimensions with cited evidence, suggests improvements, and generates a PRD,
architecture, database schema, API spec, roadmap and (for business ideas) a launch plan. Results
export to PDF, Word, Markdown or ZIP.

It is the semester AI Lab project (repo: https://github.com/Humayunkhalid5/ideaform). It is built
as a small SaaS: a product app for founders plus a separate admin portal for the IdeaForm team.

Key principles:
- **One LLM provider: Groq.** Fast tier `openai/gpt-oss-20b` for classification and extraction,
  strong tier `openai/gpt-oss-120b` for evaluation and blueprint generation.
- **No paid search API.** IdeaForm's own scraper asks official open APIs (Wikipedia, Hacker News,
  GitHub, arXiv opt-in, Wikidata, OpenStreetMap) which pages to read, then crawls them under
  robots.txt.
- **Map and places use free, keyless services** (Photon, Open-Meteo, Nominatim, Overpass, Wikidata,
  OpenStreetMap tiles).

## Tech stack

| Layer | Tech |
| --- | --- |
| Web app (`frontend/`) | Next.js 15 (App Router), React 19, TypeScript, Tailwind CSS 4, Leaflet, Recharts, Mermaid, react-markdown, lucide-react |
| Admin portal (`admin/`) | Next.js 15, React 19, Tailwind 4, Recharts |
| API (`backend/`) | Python 3.11+, FastAPI, Pydantic 2, SQLAlchemy 2, Alembic, psycopg 3 |
| AI / agents | Groq (OpenAI-compatible API), LangGraph orchestration, embeddings from `EMBEDDING_BACKEND`: pretrained `all-MiniLM-L6-v2` (sentence-transformers) or our own from-scratch Word2Vec (NumPy); `ms-marco-MiniLM-L-6-v2` reranker |
| Scraping | httpx, trafilatura, optional Playwright; robots.txt guard and network guard |
| Database | PostgreSQL 16 + pgvector (falls back to `REAL[]` without pgvector on stock Windows PostgreSQL) |
| Jobs | Celery + Redis (Docker), or inline in the API with `JOBS_INLINE=true` (local Windows) |
| Exports | ReportLab (PDF), python-docx (Word), Markdown, ZIP |
| Auth | JWT (python-jose), bcrypt; admin portal adds TOTP 2FA (pyotp, qrcode) and Fernet-encrypted secrets |

`server/` is a small, mostly unused Express + `pg` stub; the real backend is `backend/`.

## Folder structure

```
ideaform project/
├── backend/                 FastAPI app
│   ├── app/
│   │   ├── main.py          product API (port 8000)
│   │   ├── admin_main.py    admin API (port 8001, routes under /admin/v1)
│   │   ├── config.py        all settings, read from repo-root .env then backend/.env
│   │   ├── api/             routers: auth, projects, versions, places, research, evaluation,
│   │   │                    advisor, blueprint, orchestration, runs, support, platform, account, health
│   │   ├── admin/           admin API: api/, core/ (deps, security, rate limit), services/, cli.py
│   │   ├── models/          SQLAlchemy models (user, project, research, evaluation, agent, admin, audit, billing, support, ...)
│   │   ├── schemas/         Pydantic request/response models
│   │   ├── services/
│   │   │   ├── llm/         Groq client, structured output, cache
│   │   │   ├── nlp/         idea understanding: extraction, clarity, enrichment, autocomplete
│   │   │   ├── research/    Research Agent: planner, open-API discovery (sources.py), openweb, findings
│   │   │   ├── scrapers/    crawler, fetcher, robots guard, netguard
│   │   │   ├── knowledge/   ingest, embeddings, vector store, hybrid retrieval, rerank, focused RAG
│   │   │   ├── evaluation/  Evaluation Agent, evidence, improve loop, compare, plan advisor
│   │   │   ├── blueprint/   Product Design + Technical Architect agents, generators, render
│   │   │   ├── orchestrator/graph.py   LangGraph pipeline (the full "analyse" run)
│   │   │   ├── places/      geocoder, ecosystem (Overpass/Wikidata), classify, website, directory
│   │   │   └── export/      PDF, Word, Markdown, diagrams, ZIP bundle
│   │   ├── worker/          Celery app and tasks (incl. admin queue)
│   │   └── db/              session, base, seed data
│   ├── migrations/versions/ Alembic 0001 … 0015
│   └── tests/               pytest suite (LLM and HTTP faked)
├── frontend/                Next.js web app (port 3000)
│   ├── app/                 landing, login, register, reset-password, impersonate,
│   │   └── (app)/           dashboard, account, support, projects/new,
│   │                        projects/[id]/{understand, research, evaluation, blueprint, run,
│   │                        missing, compare, versions, documents, export}
│   ├── components/          areas/ (map), evaluation/, blueprint/, plan/, research/, run/, ui/, ...
│   └── lib/                 api.ts, types.ts, places.ts, idea.ts, saas.ts
├── admin/                   admin portal (port 3001): users, projects, runs, tickets, plans,
│                            knowledge, announcements, team, audit, settings, system
├── docs/                    SRS, architecture, database design, AI design, implementation plan,
│                            phase2–6 notes, admin_portal.md, areas_map.md
├── scripts/                 run_local.ps1, dev_db.ps1, seed_kb/, eval, backup, pgvector, blackbox tests
├── rag/                     curated knowledge notes (validation, competitors, MVP, risks, ...)
├── data/                    sample ideas, dataset catalogue, eval labels, scraped corpus
├── 10 sample datasets/      raw CSV datasets used to seed the knowledge base
├── Yelp-JSON/               Yelp dataset (large, local only)
├── design/stitch/           UI mockups
├── backups/                 pg_dump backups (local only)
├── DESIGN.md, UI_BUILD_GUIDE.md   UI rules (read before UI work)
├── CLAUDE.md, CONTRIBUTING.md
├── docker-compose.yml, Makefile, start_ideaform.cmd
└── .env / .env.example
```

## How to run it

### Local on Hamza's PC (Windows, no Docker) — current setup

| Part | Address |
| --- | --- |
| Web app | http://localhost:3000 |
| API | http://localhost:8000 (`/docs`, `/health/ready`) |
| Admin portal | http://localhost:3001 (admin API http://localhost:8001) |
| PostgreSQL | local server on `localhost:5432` (from `.env` `DATABASE_URL`) |
| LLM | Groq (`GROQ_API_KEY` in `.env`) |

`.env` has `JOBS_INLINE=true`, so Redis and Celery are not needed.

Start the API and web app by hand (Python venv is `backend\.venv`):

```powershell
# API
cd backend
.venv\Scripts\alembic upgrade head
.venv\Scripts\python -m uvicorn app.main:app --reload --port 8000

# Web app (new terminal)
cd frontend
npm install
npm run dev

# Admin (optional)
cd backend; .venv\Scripts\python -m uvicorn app.admin_main:app --reload --port 8001
cd admin;   npm run dev
```

One-command alternative: `start_ideaform.cmd` or
`powershell -ExecutionPolicy Bypass -File scripts\run_local.ps1`. Note that this script starts its
**own private PostgreSQL on port 5434** (data in `.pgdata\`) and expects
`DATABASE_URL=...@localhost:5434/ideaform`, which is different from the 5432 server the current
`.env` points at. Pick one and keep `.env` in step.

First admin: `cd backend; .venv\Scripts\python -m app.admin.cli create-superadmin --email you@example.com`

### Docker

```bash
cp .env.example .env            # set JWT_SECRET and GROQ_API_KEY
docker compose up -d --build    # db, redis, api, worker, web, admin-api, admin-web, admin-worker
docker compose exec api alembic upgrade head
curl -fsS localhost:8000/health/ready
```

### Checks

- Backend tests: `cd backend; .venv\Scripts\python -m pytest` (needs a disposable `TEST_DATABASE_URL`; every table in it is dropped)
- Frontend: `cd frontend; npx tsc --noEmit; npm run build`
- `make health`, `make migrate`, `make test`, `make blackbox`

## Key features and pipelines

### 1. Idea intake and understanding
`POST /projects` saves the project and version 1. `POST /projects/{id}/understand` classifies the
idea and extracts problem, users, features, technologies and requirement candidates
(`services/nlp/`). The user confirms or edits requirements. Ideas are versioned
(`/projects/{id}/versions`, restore an earlier one). Users choose technical or non-technical mode.

### 2. Research (Research Agent)
Plans 4–8 queries, asks open APIs for candidate URLs (`services/research/sources.py`), crawls
permitted pages with the self-hosted scraper (robots.txt, rate limits, provenance log), and stores
them in the project's knowledge base. Findings are also turned into requirements. Users can upload
PDF/DOCX/TXT/MD (max 10 MB).

### 3. Knowledge engine (RAG)
Three knowledge bases: **KB-A / KB-B** (shared, seeded from `rag/`, datasets and collected
sources via `scripts/seed_kb/`) and **KB-C** (per project). Chunks of 300 words / 40 overlap,
embeddings (see below), hybrid search (semantic + keyword with RRF, filters, cross-encoder rerank),
plus requirement-focused retrieval (`knowledge/focus.py`).

**Embedding backends.** `EMBEDDING_BACKEND=sentence-transformers` (default, pretrained MiniLM)
or `word2vec`: skip-gram with negative sampling written and trained from scratch in
`knowledge/word2vec.py` (NumPy only, 384-d, SIF text vectors), trained by
`scripts/train_word2vec.py` on KB-A + KB-B only (never KB-C) into `WORD2VEC_MODEL_PATH`.
Each vector stores its `model_name`; `semantic_search()` only compares vectors of the active
model and logs a warning about others. After switching or retraining, stop the API, back up,
and run `scripts/reembed_all.py` (one transaction, `--dry-run`); switching back and re-running
it restores MiniLM. The reranker is pretrained as well: `RERANKER_ENABLED=false` turns it off.
Maths, commands and the MiniLM vs Word2Vec table: `docs/AI_DESIGN.md` §3.4.

### 4. Evaluation and improvement loop
The Evaluation Agent scores **six dimensions** with cited evidence, claim labels and confidence,
plus risks, a Devil's Advocate, improvements, alternatives, competitors and business model.
`/improve` applies accepted suggestions to build the next version and re-evaluates; `/compare`
shows per-dimension score changes. Non-technical projects auto-improve during a full run
(`AUTO_IMPROVE_*` settings).

### 5. Blueprint
Product Design and Technical Architect agents generate PRD, UI/UX concepts, architecture
(Mermaid), ER diagram, API spec and roadmap. Each section can be regenerated or edited, and keeps
its own version history.

### 6. Orchestration (full analysis)
`POST /projects/{id}/analyse` runs the whole LangGraph pipeline in the background
(`services/orchestrator/graph.py`): understand → research → evaluate → validate evidence →
improvement (non-technical) → business → product design → technical architect → documentation
(adds startup launch plan for business projects). `GET /runs/{id}` shows every step, tokens and
errors. Interrupted inline runs are marked failed on API restart.

### 7. Export
`POST /projects/{id}/export?format=pdf|docx|md|zip`.

### 8. Location: autocomplete, area chips and the ecosystem map (new)
In the Understanding tab's Location section (`docs/areas_map.md`):
- **Autocomplete** (`GET /geo/suggest`, `components/areas/PlaceSearch.tsx`): typing queries
  **Photon** (OpenStreetMap data). If Photon fails it is skipped for 15 minutes and
  **Open-Meteo (GeoNames)** answers. **Nominatim** is used only for a finished search (Enter /
  "Search the whole map") because its policy forbids autocomplete.
- **Current position** (`GET /geo/reverse`): browser geolocation (localhost or https only) then
  Nominatim reverse geocoding.
- **Area chips** (`/projects/{id}/areas`, column `projects.areas`, migration `0010`): up to
  **6 areas** to compare. The first area is the project's main location; changing it marks the
  spec as changed. `POST /projects/{id}/areas/{area_id}/main` makes another area the main one.
- **Places around an area** (`GET /projects/{id}/areas/{area_id}/places`, `services/places/`):
  **Overpass** (OpenStreetMap) and **Wikidata** results, classified by rules (`classify.py`:
  coworking spaces, incubators, tech parks, etc.). With `web=true` it also reads places' own
  websites and operator pages (`website.py`, `directory.py` / `directory.json`), respecting
  robots.txt. `pending` means pages are still being read; repeat the request for the rest.
  A listing needs a name, an address and a quoted proof URL; no model writes listings.
- **Map** (`components/areas/EcosystemMap.tsx`, `AreaExplorer.tsx`, `ListingCard.tsx`):
  **Leaflet** with standard **OpenStreetMap tiles**, loaded client-only (`next/dynamic`,
  `ssr: false`). Light/dark looks are CSS filters (`.if-map`); pin colours are `--if-pin-*`
  tokens paired with category icons (`lib/places.ts`).
- Limits: max 1 Nominatim request/second app-wide, one Overpass query at a time.
  Tests: `backend/tests/test_places.py`.

### 9. SaaS accounts and admin portal
User accounts, plans and daily token quotas (`DAILY_TOKEN_LIMIT_PER_USER`, 429 when spent),
support tickets, announcements, "download my data", account deletion. The admin portal has
RBAC roles, 2FA, audit logs, user impersonation, run monitoring and system health
(`docs/admin_portal.md`).

## Environment variables (names only)

All live in `.env` (git-ignored); `.env.example` lists every one. Never commit values.

**Core:** `ENVIRONMENT`, `DATABASE_URL`, `REDIS_URL`, `JWT_SECRET` (32+ chars, required),
`JWT_ACCESS_TOKEN_MINUTES`, `LOG_LEVEL`, `JOBS_INLINE`, `TEST_DATABASE_URL`

**LLM:** `GROQ_API_KEY` (required), `GROQ_API_KEYS`, `GROQ_BASE_URL`, `LLM_MODEL_FAST`,
`LLM_MODEL_STRONG`, `LLM_CONTEXT_WINDOW`, `LLM_REQUEST_TIMEOUT`, `LLM_TEMPERATURE`,
`LLM_MAX_TOKENS`, `EMBEDDING_MODEL`, `RERANKER_MODEL`

**Discovery and scraper:** `SEARCH_SOURCES`, `SEARCH_MAX_RESULTS`, `SEARCH_RESULTS_PER_RUN`,
`SEARCH_CACHE_TTL_HOURS`, `SCRAPER_USER_AGENT`, `SCRAPER_RESPECT_ROBOTS`,
`SCRAPER_MIN_DELAY_SECONDS`, `SCRAPER_MAX_PAGES_PER_RUN`, `SCRAPER_MAX_BYTES_PER_PAGE`,
`SCRAPER_PLAYWRIGHT_ENABLED`, `SCRAPER_TIMEOUT_SECONDS`, `SCRAPER_MIN_WORDS`, `SCRAPER_CONTACT`,
`SEC_CONTACT_EMAIL`

**Knowledge engine:** `HF_HOME`, `EMBEDDING_BACKEND`, `WORD2VEC_MODEL_PATH`, `RERANKER_ENABLED`, `CHUNK_WORDS`, `CHUNK_OVERLAP_WORDS`,
`RETRIEVAL_SEMANTIC_K`, `RETRIEVAL_KEYWORD_K`, `RETRIEVAL_RERANK_K`, `RETRIEVAL_FINAL_K`,
`MAX_UPLOAD_BYTES`

**Limits and auto-improve:** `DAILY_TOKEN_LIMIT_PER_USER`, `AUTH_RATE_LIMIT_ATTEMPTS`,
`AUTH_RATE_LIMIT_WINDOW_SECONDS`, `AUTO_IMPROVE_ROUNDS`, `AUTO_IMPROVE_TARGET_SCORE`,
`AUTO_IMPROVE_MIN_GAIN`, `AUTO_IMPROVE_TOKEN_BUDGET`, `AUTO_IMPROVE_MAX_SECONDS`

**SaaS / admin:** `APP_URL`, `CORS_ORIGINS`, `ADMIN_URL`, `ADMIN_API_URL`, `ADMIN_CORS_ORIGINS`,
`MAIN_API_INTERNAL_URL`, `ADMIN_JWT_SECRET` (required for admin API), `ADMIN_TOTP_ENCRYPTION_KEY`
(required for admin API), `ADMIN_COOKIE_DOMAIN`, `ADMIN_ACCESS_TOKEN_MINUTES`,
`ADMIN_REFRESH_TOKEN_HOURS`, `ADMIN_REQUIRE_2FA`, `DATA_EXPORT_DIR`

**Email:** `SMTP_HOST` (empty = emails go to the API log), `SMTP_PORT`, `SMTP_USER`,
`SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS`

**Frontend (set by compose / Next.js):** `NEXT_PUBLIC_API_URL`, `NEXT_PUBLIC_ADMIN_API_URL`

## Branches

| Branch | Owner / purpose |
| --- | --- |
| `main` | Stable branch of the shared repo |
| `saba-module` | Saba's module work |
| `Hamza` | Hamza's branch (git user `242712-ai`) |

`CONTRIBUTING.md` also describes a `dev` integration branch and `feature/<name>` / `fix/<name>`
branches; the local checkout was on `feature/admin-portal` when this file was written.
Commit style: `<type>: <summary>` with type `feat|fix|docs|refactor|test|chore`.

## Rules worth remembering

- UI work: read `DESIGN.md` first and use the `ideaform-ui-taste` skill; never show phase or
  release status in the UI.
- `GROQ_API_KEY` is never logged, returned or committed. The API refuses to start with a weak
  `JWT_SECRET` (except `ENVIRONMENT=test`).
- Tests fake the LLM and all HTTP; they never use the Groq key.
- Design docs: `docs/SRS.md`, `docs/architecture.md`, `docs/database_design.md`,
  `docs/AI_DESIGN.md`, `docs/implementation_plan.md`, `docs/phase*.md`.
