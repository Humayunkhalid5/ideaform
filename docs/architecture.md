# Ideaform: System Architecture

| Field | Value |
| --- | --- |
| Document | architecture.md |
| Version | 1.0 (blueprint freeze) |
| Related docs | SRS.md, database_design.md, AI_DESIGN.md, implementation_plan.md |

---

## 1. Architectural Principles

1. **Layered and modular:** each engine has one responsibility and can be replaced without rebuilding the app.
2. **Central orchestrator, few agents:** six agents, coordinated by one workflow, using shared NLP and RAG services.
3. **Evidence first:** every claim is traceable to a source or labelled as assumption/suggestion.
4. **One database:** PostgreSQL (+ pgvector) for relational data, vectors, runs, and artifacts.
5. **Asynchronous long tasks:** heavy AI work runs in background workers, never blocking the UI.
6. **Provider independence:** LLM and search providers sit behind interfaces.
7. **Privacy by design:** project-level isolation for private knowledge.
8. **No paid search API:** discovery uses IdeaForm's own scraper over official, keyless APIs (Wikipedia, Hacker News, GitHub, optionally arXiv; Wikidata for official websites; OpenStreetMap for places), and all page content is fetched by our own crawler under robots.txt.

---

## 2. High-Level Architecture (six layers)

```mermaid
flowchart TB
    subgraph L1[1. User Application]
        UI[Next.js UI: idea submission, dashboard, workspace, reports]
    end
    subgraph L2[2. Project Understanding Layer]
        NLP[NLP: classification, requirement extraction, idea structuring]
    end
    subgraph L3[3. Research and Knowledge]
        RE[Research Engine: web search, competitors, market]
        KE[Knowledge Engine: RAG, embeddings, hybrid search]
    end
    subgraph L4[4. Intelligence Orchestrator]
        ORC[LangGraph workflow: agents, validation, evidence synthesis]
    end
    subgraph L5[5. Engines]
        EV[Evaluation Engine: feasibility, risks, improvements]
        GEN[Generation Engine: design, architecture, docs, roadmap]
    end
    subgraph L6[6. Workspace and Export]
        WS[Editable artifacts, version history, PDF, Markdown, ZIP]
    end
    UI --> NLP --> ORC
    ORC <--> RE
    ORC <--> KE
    ORC --> EV
    ORC --> GEN
    EV --> WS
    GEN --> WS
    WS --> UI
```

### Layer responsibilities

| Layer | Responsibility | Main technology |
| --- | --- | --- |
| User Application | Idea submission, dashboard, workspace, reports | Next.js, TypeScript, Tailwind, shadcn/ui |
| Project Understanding | Classify idea, extract requirements, structure it | spaCy, Sentence Transformers, LLM |
| Research Engine | Live web research, competitors, market data | Own open-API discovery scraper (`research/sources.py`); self-hosted scraper (httpx + Playwright) with robots.txt guard and per-platform adapters for content |
| Knowledge Engine | Ingestion, embeddings, hybrid retrieval, reranking | PostgreSQL + pgvector, local sentence-transformers + cross-encoder |
| Intelligence Orchestrator | Runs agent workflows, validates, synthesises evidence | LangGraph, Pydantic |
| Evaluation Engine | Six-dimension scoring, risks, improvements | Local LLM + retrieved evidence |
| Generation Engine | PRD, diagrams, schema, API spec, UI/UX, roadmap | Local LLM + templates |
| Workspace and Export | Artifacts, versions, export | PostgreSQL, python-docx, ReportLab |

---

## 3. Deployment Architecture

```mermaid
flowchart LR
    Browser --> Web[Next.js container :3000]
    Web --> API[FastAPI container :8000]
    API --> DB[(PostgreSQL + pgvector :5432)]
    API --> Redis[(Redis :6379)]
    Redis --> Worker[Celery worker container]
    Worker --> DB
    Worker --> LLM[Groq LLM API - HTTPS]
    Worker --> Scraper[Scraper - httpx + Playwright]
    Worker --> OpenAPIs[Official open APIs - discovery: Wikipedia, HN, GitHub, arXiv, Wikidata, OSM]
    Scraper --> Web2[Public web pages, robots.txt checked]
```

### Containers (docker-compose)
| Service | Image / build | Purpose |
| --- | --- | --- |
| `web` | Node 20 | Next.js frontend |
| `api` | Python 3.11 | FastAPI REST API |
| `worker` | Same as api | Celery tasks (research, agents, generation, export) |
| `db` | `pgvector/pgvector:pg16` | PostgreSQL with vector extension |
| `redis` | `redis:7` | Queue and cache |

The API and worker call the hosted Groq API over HTTPS with a key supplied by `.env`; the key never enters an image, the browser, or the repository. The `worker` image bundles Chromium/Playwright for JS-rendered pages.

### Configuration (environment variables)
```
DATABASE_URL=postgresql+psycopg://user:pass@db:5432/ideaform
REDIS_URL=redis://redis:6379/0

# LLM provider: hosted Groq API
GROQ_API_KEY=...                      # .env only - never committed or logged
GROQ_BASE_URL=https://api.groq.com/openai/v1
LLM_MODEL_FAST=openai/gpt-oss-20b     # extraction, drafts, query planning
LLM_MODEL_STRONG=openai/gpt-oss-120b  # evaluation, generation
LLM_CONTEXT_WINDOW=8192
LLM_REQUEST_TIMEOUT=180
LLM_TEMPERATURE=0.2
LLM_MAX_TOKENS=4096
EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
RERANKER_MODEL=cross-encoder/ms-marco-MiniLM-L-6-v2

# Live discovery - own scraper over official open APIs, no key
SEARCH_SOURCES=wikipedia,hackernews,github   # add arxiv if your network may use its API
SEARCH_MAX_RESULTS=10
SEARCH_RESULTS_PER_RUN=40
SEARCH_CACHE_TTL_HOURS=168

# Self-hosted scraper
SCRAPER_USER_AGENT="IdeaformBot/1.0 (+contact-url)"
SCRAPER_RESPECT_ROBOTS=true
SCRAPER_MIN_DELAY_SECONDS=2
SCRAPER_MAX_PAGES_PER_RUN=40
SCRAPER_MAX_BYTES_PER_PAGE=2000000
SCRAPER_PLAYWRIGHT_ENABLED=true
SCRAPER_TIMEOUT_SECONDS=20

JWT_SECRET=...
DAILY_TOKEN_LIMIT_PER_USER=...
```

---

## 4. Backend Structure

```
backend/
  app/
    main.py                  # FastAPI entry
    core/                    # config, security, logging
    api/                     # routers: auth, projects, research, evaluation, generation, export
    models/                  # SQLAlchemy models
    schemas/                 # Pydantic request/response and LLM output schemas
    services/
      nlp/                   # classification, extraction
      knowledge/             # ingestion, chunking, embeddings, hybrid search, rerank
      research/              # open-API discovery scraper (sources.py, cli.py), crawl queue, provenance
      scrapers/              # universal scraper, robots/rate-limit guard, platform adapters, text extraction
      llm/                   # LLMProvider interface over the Groq API, JSON-validated calls
      evaluation/            # scoring, risk, improvement
      generation/            # PRD, diagrams, schema, API spec, roadmap
      export/                # markdown, pdf, zip
    agents/                  # six agents and the LangGraph workflow
    workers/                 # Celery app and tasks
    prompts/                 # versioned prompt templates
  tests/
  alembic/
```

### Frontend structure
```
frontend/
  app/                       # Next.js routes: /login, /dashboard, /projects/[id]/...
  components/                # ScoreCard, SourceList, VersionCompare, MermaidViewer, ...
  lib/                       # API client, types
```

---

## 5. Main Processing Pipeline

```mermaid
sequenceDiagram
    participant U as User
    participant W as Web UI
    participant A as FastAPI
    participant Q as Celery Worker
    participant O as Orchestrator
    participant D as PostgreSQL
    U->>W: Submit idea (category, description, help level)
    W->>A: POST /projects
    A->>D: Save project + version 1
    A->>Q: enqueue understand_idea
    Q->>O: NLP extraction
    O->>D: Save requirements
    A-->>W: Extracted structure (user confirms or edits)
    U->>W: Confirm
    W->>A: POST /projects/{id}/analyse
    A->>Q: enqueue analysis_run
    Q->>O: Run workflow (research, retrieval, evaluation, generation)
    O->>D: Save sources, chunks, evaluation, artifacts, agent_runs
    W->>A: Poll or stream status
    A-->>W: Results ready
```

### Steps in detail
1. **Intake:** project and version 1 are saved.
2. **Understanding:** NLP extracts category, problem, users, features, technologies, and requirement candidates. The user confirms.
3. **Research:** the Research Agent plans queries, asks the open-API discovery scraper for candidate URLs, then crawls those pages (plus curated KB sources) with the universal scraper, respecting robots.txt and rate limits, and stores sources with provenance.
4. **Retrieval:** passages are chunked, embedded, and queried with hybrid search across KB-A, KB-B, and KB-C (filtered by project and user).
5. **Evaluation:** the Evaluation Agent scores six dimensions using retrieved evidence.
6. **Business and design:** Business and Product Design agents produce the business model, requirements, and user flows.
7. **Technical design:** the Technical Architect Agent produces stack, architecture, schema, and API design.
8. **Documentation:** the Documentation Agent assembles the PRD, roadmap, and exports.
9. **Validation:** an evidence check confirms citations exist and claim labels are set.
10. **Delivery:** artifacts are saved and shown in the workspace.

---

## 6. Agent Workflow (LangGraph)

> Phase 6: the graph is understand → research (also turns findings into requirements) →
> evaluate → validate evidence → **improvement** (non-technical only: apply the plan,
> re-understand, re-evaluate, keep the best version) → business → product design →
> technical architect → documentation (adds the startup launch plan for business projects).
> See `phase6_guided_rag.md`.

```mermaid
flowchart TD
    S([Start: confirmed idea]) --> R[Research Agent]
    R --> K[Retrieve from KB: hybrid search]
    K --> E[Evaluation Agent]
    E --> B[Business Agent]
    B --> P[Product Design Agent]
    P --> T[Technical Architect Agent]
    T --> V{Evidence validation}
    V -- fails --> R2[Retry or flag low confidence]
    R2 --> E
    V -- passes --> D[Documentation Agent]
    D --> X([Save artifacts and finish])
```

### Shared state object
```python
class ProjectState(TypedDict):
    project_id: str
    version_id: str
    category: str
    idea_summary: str
    requirements: list[dict]
    sources: list[dict]          # url, title, date, passages
    evidence: list[dict]         # retrieved chunks with ids
    evaluation: dict             # six dimensions
    business_model: dict
    product_design: dict
    technical_design: dict
    artifacts: dict
    errors: list[str]
    status: str
```

### Agent summary
| Agent | Inputs | Tools | Output |
| --- | --- | --- | --- |
| Research | idea summary, keywords | search API, fetcher, RAG | sources, competitor list |
| Evaluation | requirements, evidence | RAG | six scores, risks, Devil's Advocate, improvements |
| Business | evaluation, evidence | RAG | customers, pricing, revenue, business model |
| Product Design | requirements | KB-B | requirements, user flows, screens |
| Technical Architect | requirements, design | KB-B | stack, architecture, schema, API |
| Documentation | all outputs | templates | PRD, roadmap, exports |

Agents are specified in detail in `AI_DESIGN.md`.

---

## 7. Knowledge Engine and Hybrid Retrieval

```mermaid
flowchart LR
    Q[Query] --> F[Metadata filter: user, project, KB, date, category]
    F --> V[Semantic search: pgvector cosine]
    F --> K[Keyword search: PostgreSQL full-text]
    V --> M[Merge: reciprocal rank fusion]
    K --> M
    M --> RR[Rerank top N]
    RR --> OUT[Top k passages with source, date, URL]
```

- **Collections** are logical, separated by the `kb` metadata column: `A` (Business), `B` (Technical), `C` (Project, private).
- **Isolation rule:** every query includes `kb IN ('A','B') OR (kb = 'C' AND project_id = :current_project AND user_id = :current_user)`.
- **Citations:** each passage keeps `source_id`, `url`, `retrieved_at`, and chunk position.

---

## 8. REST API Overview

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | `/auth/register`, `/auth/login` | Account and token |
| GET/POST | `/projects` | List / create projects |
| GET/PATCH/DELETE | `/projects/{id}` | Read, update, delete |
| POST | `/projects/{id}/understand` | Run NLP extraction |
| PATCH | `/projects/{id}/requirements` | Confirm or edit requirements |
| POST | `/projects/{id}/analyse` | Start full analysis (background) |
| GET | `/runs/{run_id}` | Status and progress |
| GET | `/projects/{id}/sources` | Research sources |
| GET | `/projects/{id}/evaluations?version=` | Evaluation per version |
| POST | `/projects/{id}/improve` | Apply improvements and create new version |
| GET | `/projects/{id}/compare?a=&b=` | Compare two versions |
| GET | `/projects/{id}/artifacts` | List artifacts |
| POST | `/projects/{id}/artifacts/{type}/regenerate` | Regenerate one section |
| PATCH | `/artifacts/{id}` | Edit artifact (creates new version) |
| POST | `/projects/{id}/documents` | Upload private document |
| POST | `/projects/{id}/export?format=pdf|md|zip` | Export |

All endpoints except auth require a valid token and verify ownership of the project.

---

## 9. Cross-Cutting Concerns

### 9.1 Security
- Argon2/bcrypt password hashing, JWT access tokens with expiry.
- Ownership check on every project, artifact, and document query.
- Input validation (Pydantic), file type and size limits for uploads.
- Secrets only from environment variables; `.env` excluded from Git.
- Prompt-injection defence: web page and document text is treated as **data, never instructions**; system prompts state this explicitly.

### 9.2 Reliability and error handling
- Retries with exponential backoff for LLM and search calls (max 3).
- Each agent step saves its output, so a failed run can resume from the last step.
- Structured LLM output is validated with Pydantic; invalid output triggers one repair attempt, then an error with partial results.
- Timeouts on all external calls.

### 9.3 Observability
- `agent_runs` table records agent name, status, timing, token counts, and errors.
- Structured logging with a run id on every log line.

### 9.4 Cost control
- Discovery costs nothing: it uses official, keyless open APIs, each within its published rate limit.
- Small quantised model for extraction and drafts, larger local model for evaluation and generation.
- Cache discovery results per query (7-day TTL) and embeddings/pages by content hash; reuse a project's scrape corpus on re-evaluation.
- Per-user daily limits, per-run discovery result caps, and a cool-down for any API that answers 403/429.
- Per-run budgets (pages, tokens, wall-clock) so one request cannot monopolise the machine.

### 9.5 Extensibility
- `LLMProvider` and `SearchProvider` interfaces allow switching vendors.
- Prompt templates are versioned files, so prompt changes are tracked in Git.
- New agents or engines can be added as new nodes in the workflow.

---

## 10. Key Design Decisions

| Decision | Reason |
| --- | --- |
| PostgreSQL + pgvector instead of a separate vector DB or MongoDB | One system for relational and vector data; easier to deploy and keep isolated |
| Six agents, not eight or ten | Less overlap, lower cost, simpler to explain and test |
| NLP and RAG as shared services | Avoids duplicated logic; every agent uses the same retrieval |
| Structured scoring instead of one success percentage | More honest and more useful |
| Hosted Groq behind one `LLMProvider` interface | Strong reasoning without owning GPU hardware; one place to change vendor, models, timeouts, and retries |
| Official open APIs for URL discovery, own scraper for content | No key, no cost, terms that allow automated use; full control over fetching, rate limits, and citation metadata (Tavily was removed in December 2026) |
| Celery workers for AI tasks | Long LLM runs must not block the API |
| Docker for everything | Reproducible setup for the team and the demo |

---

## 11. Risks and Mitigations

| Risk | Mitigation |
| --- | --- |
| LLM hallucination | Retrieved evidence, citations, claim labels, evidence validation step |
| A discovery API busy or down | Cached discovery results, curated seed URLs, and pre-scraped sample projects |
| Target sites block scraping, change markup, or forbid it in their terms | robots.txt and terms checks, per-domain rate limits, per-platform adapters, cached corpora, pre-scraped sample projects for the demo |
| Local model too slow or too weak on demo hardware | Quantised models, fast/strong split, longer timeouts, cached runs, deterministic extractive fallback |
| High API cost | Cheaper dev model, caching, daily limits |
| Poor retrieval quality | Hybrid search, reranking, tested against a labelled query set |
| Scope creep | Frozen blueprint, phase gates, "do not build initially" list |
| Prompt injection from web content | Treat external text as data; strip instructions; restrict tools |
| Scraped corpus full of low-quality or off-topic pages | Domain allowlist/denylist, content-quality filter before embedding, dedupe by hash and near-duplicate |

## 12. SaaS accounts and the Admin Portal

IdeaForm runs as a multi-tenant SaaS: every customer has a plan with limits (tokens a day,
projects, analyses a month), an account status (active, suspended, pending deletion) and a
help center. The team runs it from a separate **Admin Portal** with its own address, API
process, secrets and sign-in (password plus authenticator code):

```
 customers ─▶ app.ideaform.app (frontend/, :3000) ─▶ api (app.main, :8000) ─┐
                                                                            ├─▶ PostgreSQL (one schema)
 IdeaForm team ─▶ admin.ideaform.app (admin/, :3001) ─▶ admin-api (app.admin_main, :8001) ─┘
                                                         └─▶ Celery queue "admin" (exports, purges)
```

The product API never imports the admin package; the two share models and one Alembic
history. Roles and permissions (RBAC), the append-only audit log, plans and usage
accounting, support tickets, announcements, platform settings, data export and account
deletion are described in [admin_portal.md](admin_portal.md).
