# Ideaform

Turn a rough idea into evidence-backed evaluation and a buildable blueprint: six analysis
dimensions, cited research, and generated PRD/architecture/roadmap.

All reasoning goes through one **Groq** provider interface: fast tier for classification
and extraction, strong tier for evaluation and blueprint generation. No paid search API is
used: IdeaForm's own scraper asks official open APIs (Wikipedia, Hacker News, GitHub, arXiv,
Wikidata, OpenStreetMap) which pages to read, and its crawler fetches them under robots.txt.

## Services

| Service | Port | What it is |
| --- | --- | --- |
| `api` | 8000 | FastAPI app (`/docs`, `/health`, `/health/ready`, `/auth`, `/projects`, `/runs`) |
| `worker` | — | Celery worker on Redis (extraction tasks) |
| `web` | 3000 | Next.js app (`/login`, `/dashboard`, `/projects/new`) |
| `admin-api` | 8001 | Admin API (`app.admin_main`, routes under `/admin/v1`), own secrets and cookies |
| `admin-web` | 3001 | Admin portal (Next.js, `admin/`): users, tickets, runs, plans, settings, audit |
| `admin-worker` | — | Celery `admin` queue and nightly schedule (exports, account purges) |
| `db` | 5432 | PostgreSQL 16 + pgvector |
| `redis` | 6379 | Broker and cache |

## Run with Docker

```bash
cp .env.example .env          # set JWT_SECRET and GROQ_API_KEY
docker compose up -d --build  # start everything
docker compose exec api alembic upgrade head
curl -fsS localhost:8000/health/ready
```

Open http://localhost:3000 and register an account.

## Run locally (Windows, no Docker)

Uses a local PostgreSQL and runs extraction jobs inside the API request
(`JOBS_INLINE=true`), so Redis and the Celery worker are not needed.

**One command.** With PostgreSQL installed under `C:\Program Files\PostgreSQL` (any
version), set these in `.env` and run the script. It creates `.venv`, installs packages,
starts a private IdeaForm database in `.pgdata\` on port 5434 (your own PostgreSQL server
is not touched), applies migrations, and opens the API and web app in two windows.

```
DATABASE_URL=postgresql+psycopg://ideaform:ideaform@localhost:5434/ideaform
JOBS_INLINE=true
JWT_SECRET=<python -c "import secrets; print(secrets.token_urlsafe(48))">
GROQ_API_KEY=<your key>
```

```powershell
powershell -ExecutionPolicy Bypass -File scripts\run_local.ps1
```

Stop the database with `scripts\run_local.ps1 -Stop`. By hand instead:

```powershell
copy .env.example .env   # then set DATABASE_URL to your local DB, JWT_SECRET, GROQ_API_KEY, JOBS_INLINE=true
cd backend
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\alembic upgrade head
.venv\Scripts\python -m uvicorn app.main:app --reload --port 8000
```

```powershell
cd frontend
npm install
npm run dev
```

**pgvector.** Stock Windows PostgreSQL has no pgvector. Migration `0001` then creates
`embeddings.embedding` as `REAL[]` and skips the HNSW index; nothing in Phase 1 reads it.
Before Phase 2 retrieval, build it with `scripts/install_pgvector_windows.ps1` (admin
"x64 Native Tools" prompt) and run `scripts/enable_pgvector.py` to convert the column.

## Admin portal

A separate app for the IdeaForm team on http://localhost:3001 (API http://localhost:8001).
`scripts\run_local.ps1` opens it next to the product. Before the first start, add
`ADMIN_JWT_SECRET` and `ADMIN_TOTP_ENCRYPTION_KEY` to `.env` (`.env.example` shows how to
generate them), then create the first Super Admin; the command prints a one-time setup link
(open it, choose a password, scan the QR code with an authenticator app):

```powershell
cd backend
..\.venv\Scripts\python -m app.admin.cli create-superadmin --email you@example.com
```

Invite everyone else from the Admins page. Roles, data, API and jobs: `docs/admin_portal.md`.

## API (Phase 1)

| Method | Path | What it does |
| --- | --- | --- |
| POST | `/auth/register`, `/auth/login` | Rate-limited per client IP (`AUTH_RATE_LIMIT_*`) |
| GET | `/auth/me` | Current user |
| GET/POST | `/projects` | List / create (creates version 1) |
| GET/PATCH/DELETE | `/projects/{id}` | Read, update, delete (owner only, others get 404) |
| GET/PATCH | `/projects/{id}/requirements` | List / edit or confirm (all-or-nothing) |
| POST | `/projects/{id}/understand` | Classify + extract structure and requirements for the current version |
| POST | `/projects/{id}/requirements/regenerate` | Re-extract requirements; keeps confirmed and user-edited rows |
| GET/POST | `/projects/{id}/versions` | List versions / add a new idea version (becomes current) |
| GET | `/projects/{id}/versions/{n}` | One version with its structure and requirements |
| POST | `/projects/{id}/versions/{n}/restore` | Make an earlier version current again |
| GET | `/runs/{id}`, `/runs/project/{id}` | Run status, model, token use and output (one run / a project's runs) |

### Phase 2: research and knowledge

| Method | Path | What it does |
| --- | --- | --- |
| POST | `/projects/{id}/research` | Research Agent: plan 4-8 queries, open-API discovery, crawl permitted pages into the project's KB-C. Optional body `{"queries": [...], "urls": [...]}` |
| GET | `/projects/{id}/sources` | Project sources (research pages and uploads) with dates, licence and a passage preview |
| GET/DELETE | `/projects/{id}/sources/{sid}` | One source with all its passages / remove it |
| POST | `/projects/{id}/documents` | Upload PDF, DOCX, TXT or MD (max 10 MB) into KB-C |
| POST | `/projects/{id}/search` | Hybrid retrieval (semantic + keyword, RRF, filters, rerank) over KB-A/B and this project's KB-C; `mode` = hybrid, vector or keyword |
| GET | `/projects/{id}/crawl` | Crawl provenance: every URL with robots decision, HTTP status, hash |
| GET | `/knowledge/stats` | Size of KB-A/B (and your KB-C), embedding column type, open-API lookups made today |

### Phase 3: evaluation and improvement loop

| Method | Path | What it does |
| --- | --- | --- |
| POST | `/projects/{id}/evaluate` | Evaluation Agent: six scored dimensions with cited evidence, claim labels and confidence; risks, Devil's Advocate, improvements, alternatives, competitors, business model |
| GET | `/projects/{id}/evaluations?version=` | Evaluations of a version (default current), newest first |
| POST | `/projects/{id}/improve` | Accept / reject / edit suggestions, build the next idea version, re-evaluate it against the previous evaluation |
| GET | `/projects/{id}/compare?a=&b=` | Per-dimension score change with a stated reason, risks and requirements changed, idea text diff |

Design notes and verification: `docs/phase3_evaluation.md`. Without a database,
`scripts/phase3_offline_demo.py` runs the evaluate → improve → compare loop against Groq.

### Phase 4: blueprint

| Method | Path | What it does |
| --- | --- | --- |
| POST | `/projects/{id}/blueprint` | Product Design and Technical Architect agents plus generators: PRD, UI/UX concepts, architecture (Mermaid), database schema (ER diagram), API specification, roadmap |
| GET | `/projects/{id}/artifacts?version=` | Newest version of each section, plus missing sections |
| GET | `/projects/{id}/artifacts/{type}/history` | Every version of one section |
| POST | `/projects/{id}/artifacts/{type}/regenerate` | Regenerate one section alone, with optional instructions |
| GET / PATCH | `/artifacts/{id}` | Read one version / save an edit as the next version |

Design notes, the comparison with `architecture.md`, and verification: `docs/phase4_blueprint.md`.

### Phase 5: orchestration and export

| Method | Path | What it does |
| --- | --- | --- |
| POST | `/projects/{id}/analyse` | One submission runs the whole pipeline (LangGraph): understanding, research, evaluation, evidence validation, business, product design, technical architecture, documentation. Runs in the background; returns a `run_id` |
| GET | `/runs/{id}` | Status, model, prompt version, tokens, duration, errors, and for an analysis every agent step (`steps`) |
| GET / POST | `/projects/{id}/reports` | The Documentation Agent's feasibility report and business model / rebuild them from the evaluation (no tokens) |
| GET | `/projects/{id}/history` | Idea versions with their evaluations and every artifact version, plus run history |
| POST | `/projects/{id}/export?format=pdf\|docx\|md\|zip&version=` | Download the project as PDF (ReportLab), Word (python-docx), Markdown, or a ZIP package |

Design notes, checks against the design docs, and verification: `docs/phase5_orchestration.md`.

`understand`, `regenerate`, `evaluate`, `improve`, `blueprint`, section regeneration and `analyse` return 429 once the user's `daily_token_limit` (tokens
used by their runs since 00:00 UTC) is spent.

## Checks

```bash
make health          # liveness + readiness
make migrate         # apply migrations
make test            # pytest inside the api container
make test-local      # pytest with backend/.venv (needs TEST_DATABASE_URL)
```

Tests need a **separate, disposable** PostgreSQL database in `TEST_DATABASE_URL`
(every table in it is dropped and recreated); without it the database tests are skipped.
The LLM is faked in tests, so no Groq key is used.

`/health/ready` returns 503 unless Postgres, Redis (skipped when `JOBS_INLINE=true`)
and the configured LLM provider all answer. It checks wiring, not model quality.

## Knowledge base (Phase 2)

```powershell
backend\.venv\Scripts\python scripts\seed_kb\collect.py         # Wikipedia, World Bank, arXiv, HN, GitHub, docs, GLEIF, EDGAR
backend\.venv\Scripts\python scripts\seed_kb\add_documents.py   # rag/ notes, data/knowledge_seed/documents/, the 10 datasets
backend\.venv\Scripts\python scripts\seed_kb\ingest.py          # clean, dedupe, chunk 300/40, embed, store (idempotent)
backend\.venv\Scripts\python scripts\eval_retrieval.py           # keyword vs vector vs hybrid on 40 labelled queries
```

Wikipedia and SEC EDGAR need a contact in the crawler User-Agent: set `SCRAPER_CONTACT`
and `SEC_CONTACT_EMAIL` in `.env`. Models download from Hugging Face on first use
(`HF_HOME` picks the cache folder). Design notes and results: `docs/phase2_intelligence.md`.

### Embedding backends: MiniLM or our own Word2Vec

`EMBEDDING_BACKEND` in `.env` picks the vector model; both give 384-d vectors.
`sentence-transformers` (the default) is the pretrained `all-MiniLM-L6-v2`. `word2vec` is a
skip-gram model with negative sampling written and trained in this repo with NumPy only
(`backend/app/services/knowledge/word2vec.py`, maths in `docs/AI_DESIGN.md` §3.4.1). Search only
compares a query with vectors of the active model, so re-embed after every switch:

```powershell
backend\.venv\Scripts\python scripts\train_word2vec.py              # KB-A + KB-B only (never KB-C); writes WORD2VEC_MODEL_PATH
powershell -ExecutionPolicy Bypass -File scripts\backup_db.ps1 -Database " ideaform"
# stop the API and workers, set EMBEDDING_BACKEND=word2vec in .env
backend\.venv\Scripts\python scripts\reembed_all.py --dry-run       # counts per model, changes nothing
backend\.venv\Scripts\python scripts\reembed_all.py                 # every KB, one transaction
backend\.venv\Scripts\python scripts\eval_retrieval.py              # report names the active model
```

Roll back: set `EMBEDDING_BACKEND=sentence-transformers` and run `reembed_all.py` again (or
restore the backup). Retraining gives a new model name, so it also needs `reembed_all.py`.
The cross-encoder reranker is pretrained too; `RERANKER_ENABLED=false` turns it off.

## Scripts and data

| Script | Purpose |
| --- | --- |
| `scripts/profile_datasets.py` | Catalogue the `10 sample datasets/` folder into `data/knowledge_seed/datasets_catalogue.{json,md}` |
| `scripts/build_eval_set.py` | Build `data/eval/classification_labels.csv` from the 10 sample ideas + 42 labelled ideas in the business-ideas dataset |
| `scripts/run_eval.py` | Classification accuracy, latency and tokens against Groq (writes `data/eval/results/`) |
| `scripts/seed_demo.py` | Demo account with the 10 sample ideas as projects (`--understand` to extract them) |
| `scripts/enable_pgvector.py` | Convert the embeddings fallback column to `vector(384)` |
| `scripts/install_pgvector_windows.ps1` | Build pgvector from the official source for local Windows PostgreSQL |
| `scripts/backup_db.ps1` | `pg_dump` the database into `backups/` |
| `scripts/seed_kb/*.py` | Collect and ingest the shared knowledge bases (see above) |
| `scripts/eval_retrieval.py` | Retrieval comparison on `data/eval/retrieval_queries.json` |
| `scripts/train_word2vec.py` | Train the from-scratch Word2Vec embedding model on KB-A + KB-B |
| `scripts/reembed_all.py` | Re-embed every chunk (KB-A, B, C) with the active embedding model (`--dry-run`) |
| `scripts/research_sample_ideas.py` | Phase 2 gate: research all 10 sample ideas and check passages and links |
| `scripts/blackbox_api_test.py` | HTTP-only test of every endpoint against a running API (uses Groq and the open discovery APIs) |

Run the Python scripts from the repo root with `backend/.venv/Scripts/python`.

## Layout

```
backend/app/        FastAPI app: config, db, models, schemas, api, services, worker
backend/migrations  Alembic; 0001 creates all 16 tables
backend/tests/      pytest suite (auth, ownership, projects, versions, quota, pipeline,
                    ingestion, retrieval, isolation, scraper compliance, discovery, secrets)
frontend/app/       Next.js app router (login, dashboard, project flow)
admin/              admin portal (Next.js, port 3001); its API is backend/app/admin/
data/               sample ideas, dataset catalogue, eval labels, scraped corpus (ignored)
docs/               the five blueprint documents
scripts/            dataset, eval, seed, backup and pgvector scripts
10 sample datasets/ raw CSV datasets (see data/knowledge_seed/datasets_catalogue.md)
```

## Configuration

All settings come from `.env` (git-ignored) via `backend/app/config.py`, which reads the
repo-root `.env` and then `backend/.env`. `.env.example` lists every variable.
`GROQ_API_KEY` is read from the environment only and is never logged, returned, or
committed. The API refuses to start if `JWT_SECRET` is a placeholder or shorter than
32 characters (only `ENVIRONMENT=test` is exempt).

## Design docs

`docs/SRS.md`, `docs/architecture.md`, `docs/database_design.md`,
`docs/implementation_plan.md`, `docs/AI_DESIGN.md`, and `docs/phase6_guided_rag.md`
(technical and non-technical modes, the self-improving analysis, requirement-focused RAG,
research findings as requirements, and the startup launch plan). UI rules: `DESIGN.md`.

Web research needs no search key: IdeaForm's scraper (`backend/app/services/research/sources.py`)
uses the Wikipedia, Hacker News and GitHub search APIs (arXiv opt-in via `SEARCH_SOURCES`),
Wikidata for competitors' official websites, and OpenStreetMap (coworking spaces, incubators and
tech parks near the founder for a business project's launch plan). Try it by hand:

```powershell
cd backend
.venv\Scripts\python -m app.services.research.cli "coffee pickup app for students" --fetch 3
```

Set `SCRAPER_CONTACT` to an email or URL of yours so Wikipedia and OpenStreetMap can reach you.

Contribution rules are in `CONTRIBUTING.md`.
