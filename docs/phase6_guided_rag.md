# Phase 6: guided mode, self-improving analysis, focused RAG and the launch plan

What changed after Phase 5, why, and where it lives in the code. Read with `AI_DESIGN.md`
(the AI design) and `architecture.md` (the pipeline); this file is the delta.

## 1. Two kinds of user (`projects.expertise`)

| | Non-technical (`non_technical`) | Technical (`technical`, default) |
| --- | --- | --- |
| New project | Background, category, describe, review (4 steps). Name optional. | Background, category, describe, depth, review. |
| Requirements | IdeaForm writes them all (`services/nlp/autocomplete.py`) and confirms them. | Extracted from the user's words; the user confirms or edits each one. |
| Research findings | Added to the requirements automatically. | Shown as suggestions with their source; the user adds, edits or dismisses each. |
| Improvement plan | Applied automatically during the full analysis (§3). | The user reviews one consolidated plan, edits or leaves parts out, applies it. |

Either mode can be switched later on the Understanding tab. Migration `0006`.

**Auto-completed specification.** One strong-tier call turns the founder's few sentences into
a title, a full brief, answers to the analyst questions, the decisions taken, and 15–30
requirements covering the whole product (journeys, roles, data, security, privacy and
compliance, payments, quality, launch scope). Its inputs are the founder's words, the
improved brief from earlier rounds (`current_spec`), RAG passages for the idea, and the
location. The brief replaces `idea_text`; the founder's words stay in
`structured_idea.user_text`. A row is labelled "from your words" only when the founder's
text carries most of its key words (`pipeline._stated_in`).

**The chosen category is kept (both kinds of user).** `projects.category_chosen` (migration `0017`)
records that the user picked the category, at creation or later through `PATCH /projects/{id}`.
Understanding then uses it and makes no classification call, also in every improvement round and
update. A project created without a category (API only) is still classified from the user's words.
`services/category_focus.py` says what each category asks for: the specification, Improve prompt and
every blueprint section read it, and Business adds the startup launch plan.

### Improve prompt (both kinds of user)

"I want to open a coffee shop" gives extraction and research almost nothing to work with. On the
new project page, **Improve prompt** (`POST /projects/improve-prompt`, `services/nlp/prompt_improver.py`,
one strong-tier call, nothing stored) completes the idea into eleven areas (ten for
software, which has no premises): the place it needs and whether an incubator helps, problem, users, functional and
non-functional requirements, operations, pricing and costs, market, rules, launch, success measures.

- The result is plain text in the same box: the user's sentence first, word for word, then the areas.
  The user edits it, answers up to five questions only they can answer, or restores their own words.
- Every detail the user did not state ends with `(assumption)`. The code decides this by comparing the
  detail with the user's text; the model's own claim is not enough. City, budget and dates are asked, not assumed.
- `services/nlp/provenance.py` reads the marks in every later stage: assumptions are never stored as
  `extracted` or as the user's words, and never set the location. Unanswered questions are missing
  information. Removing a mark confirms the line.
- "N of 11 areas have details" is counted from the text on screen. It measures coverage, not correctness.
- Limits: the daily AI budget must not be used up, and 20 calls per user per hour. There is no project yet
  to book the tokens on, so these calls are not added to the daily total.

## 2. Consolidated improvement plans

The critique returns one end-state plan (5–8 changes) that covers every dimension below
80, each with the requirement rows it adds (`Improvement.requirements`). `POST /improve`
with `apply_all: true` applies the whole plan in one round. The plan is built from the
current requirements and the evidence; rewrites see both too (`improve._rewrite_context`).

## 3. Self-improving analysis (non-technical)

The orchestrator has an `improvement` step after evidence validation
(`orchestrator/graph.py`, `auto_improve`). It applies the plan, re-understands the new
version, and re-evaluates it against the previous evaluation, repeating while the score
rises. It stops at `auto_improve_rounds` rounds, at `auto_improve_target_score`, when a
round gains less than `auto_improve_min_gain`, or when its own token/time budget runs out.
The **best-scoring** version becomes current; the blueprint and reports are built from it.
Technical projects skip the step.

## 4. Requirement-focused RAG (`services/knowledge/focus.py`)

Problem: a short prompt ("build me a coffee website") searched for its topic word and
showed whole documents, much of them unrelated.

* **Need profile.** Built from the requirements (must > should > could), features and
  users. Words that say nothing about the need ("app", "website", "platform") are dropped;
  the title's subject is the *topic*.
* **Requirement-driven queries.** Research plans its web queries from the requirements
  (`research/planner.py`); evaluation adds the strongest need terms to every dimension
  query (`evaluation/evidence.py`).
* **Relevance filter.** A passage counts as evidence only when it covers at least two need
  terms beyond the topic word (`is_relevant`). "Coffee prices rose in Brazil" is dropped
  for a coffee-ordering site; "cafes with mobile pre-order and pickup slots" is kept.
* **Focused excerpts.** Agents and users see only the sentences of a document that serve
  the requirements, each tagged with the requirement it supports (`focus`,
  `focused_text`). `GET /projects/{id}/sources` returns `highlights`, `needs`,
  `relevance` and `relevant`, sorted most useful first; the full text stays one click away.

Order of work: requirements first, then RAG uses them, then the findings feed back into
the requirements (§5), then evaluation and the blueprint.

## 5. Research findings become requirements (`services/research/findings.py`)

After research stores its sources, focused excerpts per need go to the fast model with the
current requirements. It proposes the requirements the evidence shows are missing, each
citing a finding. Suggestions without a finding, or that repeat an existing row, are
dropped. Rows are stored with `source='research'`, a `rationale` and their `evidence`
(title, URL, excerpt). Non-technical: confirmed at once. Technical: pending until the user
adds them (`PATCH /requirements`), edits them, or dismisses them
(`DELETE /requirements/{id}`); pending rows are not part of the specification
(`pipeline.active_requirements`). Migration `0008`.

## 6. Startup launch plan (business projects)

A blueprint section (`launch_plan`, migration `0007`) for business projects only
(`schemas.blueprint.applicable_types`): stages aligned with the roadmap, local incubators,
accelerators, grants and competitions, startups that succeeded with a similar idea,
registration, licences, funding path, banking, hiring, first customers and a 90-day
checklist.

* **Location** comes from the new-project form, the Understanding tab, or NLP, and is only
  kept when the founder actually wrote it (`pipeline.adopt_location`).
* **Sources.** A web search for the place (IdeaForm's keyless open-web scraper;
  section 14) plus focused passages from the knowledge bases
  (`blueprint.agent.knowledge_support`). IdeaForm does not scrape Google or Reddit: it uses
  official search APIs and the polite crawler (robots.txt, rate limits).
* **Places near the founder.** Coworking spaces, shared offices, incubators and technology
  parks mapped in OpenStreetMap (`research.openweb.local_places`) are listed in their own
  table ("Places to work from in ...") with address, website and map link, and are given to
  the model as cited sources, so it may name them in the programmes. The model never writes
  that list.
* **Start cheaply and fund it.** `premises` lists low-cost ways to get a place to work or
  sell from that fit the business (home, coworking day pass, shared kitchen, kiosk, chair
  rental), cheapest first; `funding_path` runs from pre-seed (savings, grants, competitions,
  incubator stipends) to seed (angels, seed funds), with bank loans and microfinance for
  shops, restaurants and other non-software businesses.
* **Location** in the plan is always the project's own, never one the model chose.
* **No invented organisations.** A programme or case study must be cited and its name must
  appear in that source (`render.review_launch_plan`); other programme-like names the
  sources do not mention are replaced with a general phrase, and a review note lists them.

## 7. Free-tier robustness

`GroqProvider` retries an HTTP 413 "over the tokens-per-minute cap" with a smaller
`max_tokens` (`llm/groq._fit_to_tpm`); prompt sizes were trimmed to fit 8k TPM.

## 8. Settings

| Setting | Default | Meaning |
| --- | --- | --- |
| `SEARCH_SOURCES` | wikipedia,hackernews,github | Discovery sources of the keyless scraper (section 14); `arxiv` is opt-in |
| `SCRAPER_CONTACT` | empty | Email or URL added to the crawler and open-data User-Agent (Wikipedia asks for one) |
| `AUTO_IMPROVE_ROUNDS` | 2 | Self-improvement rounds per non-technical analysis |
| `AUTO_IMPROVE_TARGET_SCORE` | 80 | Stop when the overall score reaches this |
| `AUTO_IMPROVE_MIN_GAIN` | 2 | Stop when a round gains less |
| `AUTO_IMPROVE_TOKEN_BUDGET` | 120000 | Extra tokens a non-technical run may spend on rounds |
| `DAILY_TOKEN_LIMIT_PER_USER` | 200000 | A non-technical full analysis uses about 90k |
| `LLM_MAX_CONCURRENCY` | 4 | Groq calls in flight at once: parallel steps such as the side-by-side blueprint sections share the per-minute budget |

## 9. Tests

`tests/test_rag_focus.py` (relevance, excerpts, findings for both modes, focused sources),
`tests/test_orchestration.py` (self-improvement keeps the best version; target stop),
`tests/test_projects.py` (modes, auto-completion, RAG grounding, location),
`tests/test_blueprint_api.py` (launch plan: only searched programmes and case studies,
business-only, no location), `tests/test_evaluation_api.py` (`apply_all`),
`tests/test_evaluation_unit.py` (413 recovery).

## 10. The system runs the phases, not the user

Nobody presses a button per phase (research, evaluate, generate schema, …).

* **Non-technical:** no phase buttons anywhere. When a project is opened and something is
  missing for the current version (an unfinished or stopped analysis, missing blueprint
  sections), the project layout resumes the analysis by itself (`POST /analyse` with
  `resume: true`) and the header shows what IdeaForm is doing. After a run stopped early
  (e.g. the AI's daily limit) it waits 3 hours before trying again. Documents are read-only;
  the improvement plan is applied automatically.
* **Technical:** one action in the header instead of a button per phase: "Run / Finish the
  analysis" (resume: only what is missing) or "Update the analysis" (all again, after their
  changes). They keep their editing tools: edit or confirm requirements, accept research
  suggestions, choose the improvement plan, regenerate one section with instructions.
* **Resume** (`orchestrator/graph.py`): research is reused when sources exist, the evaluation
  and its improvement when the version is evaluated, and only missing blueprint sections are
  generated. `GET /projects/{id}` returns `analysis` (evaluated, blueprint_missing, complete,
  active and last run) for the UI.
* Pages refresh by themselves when a running analysis ends (`useWhenAnalysisFinishes`).

## 11. Changes flow through by themselves

Editing the specification updates everything built on it, with no button to press.

* A spec change (editing a requirement's text or priority, adding a research suggestion,
  removing an active requirement, regenerating or re-reading requirements, a new location or
  category) sets `project_versions.spec_changed_at` (migration `0009`). Confirming a row as it
  is, or dismissing a pending suggestion, is not a change.
* When it is newer than the latest evaluation, `analysis.stale` is true. Once the user has
  stopped editing for 20 seconds the project layout starts an update (`POST /analyse
  {refresh: true}`); the header counts down, and technical users also get "Update now".
* **Refresh mode:** research is reused; the evaluation and every blueprint section are made
  again for the new requirements, except sections the user edited by hand. For a
  non-technical project IdeaForm's own specification (brief and requirements) is rebuilt too,
  and the new location overrides any place in the old brief. No self-improvement rounds run
  in an update. Live: a location change was applied in 5.5 minutes / 53k tokens.

## 12. Only authentic, project-related evidence reaches the user

* **One rule** (`focus.is_authentic`) decides what may be shown or used as evidence:
  - a page crawled for the project (KB-C web) must be about the project's subject; sharing
    vocabulary with a long requirement is not enough;
  - a document the user uploaded counts when it is about the subject or covers one requirement
    closely (the user chose it);
  - shared guides (KB-A/KB-B notes) count when they are about the subject or cover a
    requirement closely; dataset profiles (mostly column names) only when about the subject.
  It is used by evaluation evidence, research findings, the sources list and the panel below.
* **One embedding call for every requirement** (`retrieval.search_many`): the requirement
  views (insights, coverage, research findings, KB-B references) ask about all their needs in
  one call, so the model runs once; each need keeps its own search and ranking, so the
  excerpts and their order do not change.
* **Evidence for your requirements** (Research tab, both users; `GET /projects/{id}/insights`):
  the whole knowledge (shared KB-A/KB-B plus the project's KB-C) is searched once per
  requirement, and only authentic excerpts are shown, cut to the sentences that serve the
  requirement, with their origin (shared business / technical knowledge, your research, your
  upload) and a link. No model call; no cross-encoder (about 1 s instead of 80 s).
* **Seeding the shared knowledge bases:** `scripts/seed_kb/add_documents.py` then
  `ingest.py` load the team's `rag/` guides and profiles of the 10 sample datasets (local,
  no network). `collect.py` adds the large web corpus (Wikipedia, World Bank, arXiv, …) and
  needs `SCRAPER_CONTACT`; the more is loaded, the more the panel and the agents can cite.

## 13. Knowledge enrichment: verified references and improvements

`services/nlp/enrichment.py`, `POST /projects/{id}/enrichment`. A narrow prompt used to find
only pages that repeat its words ("barber shop" finds only "barber shop"). The chain keeps the
existing retriever and widens and then checks what comes back:

1. **Query expansion** (fast tier, JSON): the planner first states `core_intent` (what the
user really asks for), then five search angles (the direct domain; an adjacent or broader
category that solves the same job; the tools, workflow or architecture; costs, business model
and compliance; growth and execution) plus a three-to-four-sentence hypothetical document
(HyDE) in standard industry words. Nothing is tied to one industry: the angles are the same
for a barber shop, a clinic or a clothing brand. If the call fails, short queries are built
from the prompt instead.
2. **Retrieval** (the existing `knowledge.retrieval`, no new store): every angle and the HyDE
passage run as their own search over KB-A/B and the project's KB-C, five passages each (up to
30 candidates), **at the same time, one database session per search**. The hits are
de-duplicated by chunk id in round-robin order, so one query cannot fill the pool.
`retrieval.search_many(..., parallel=True)` gives exactly the ranking of the one-after-the-
other run (a test checks this); it falls back to one after the other on SQLite or when a
session cannot be opened.
3. **Reranking** (the existing local cross-encoder, no API key): every candidate is scored
against the original prompt and only the best eight reach the model. Each keeps its exact
metadata: chunk id, title, URL, KB, chunk index, publisher and date. `RERANKER_MODEL`
selects the model (e.g. `BAAI/bge-reranker-base`); `RERANKER_ENABLED=false` keeps the fused
order.
4. **Verified extraction** (strong tier, JSON): the prompt asks the model to filter ruthlessly
against the core intent, to bridge adjacent concepts into this project, to stay grounded and
to name the gaps. The answer holds `verified_references` (ref id plus an exact quote),
`extracted_insights` (each with `ref_ids` and `citations` such as `[R1]`, `cross_domain` when a
passage from another industry was adapted), `project_improvements` (title, change, dimension,
the requirement sentences it adds, and its citations) and `missing_data`.

**Grounding rules, applied in code, not by the prompt alone:** a citation to a passage that
was not retrieved is dropped; a quote that is not found word for word in its passage is
dropped; an insight or improvement left with no verified reference is dropped. Every removal
is listed in `dropped` with its reason, so the answer is auditable. The endpoint writes
nothing: it is a report for the caller.

Related: `GET .../insights` and `GET .../coverage` ask every requirement in one batched search
(`retrieval.search_many`), and `RERANKER_MODEL` / `RERANKER_ENABLED` change the reranking for
the whole app.

## 14. Keyless discovery, live updates and request safety

**Open-web discovery** (`services/research/sources.py`, used by `openweb.py`). Research finds
pages through official, keyless APIs only (Tavily was removed in December 2026), then the
curated seed URLs when every API is unreachable. Run it by hand with
`python -m app.services.research.cli "your idea" --fetch 3` from `backend/`:

* Wikipedia search (MediaWiki API) with the articles' lead sections, and Hacker News (Algolia
  API) for founders' write-ups and the articles builders discuss. A hit must share the
  project's subject or two of its key terms (`openweb.on_topic`); the planner's own words
  ("market size demand growth") do not count. The crawler then reads the pages, and the
  authenticity filter (section 12) decides what reaches the user.
* GitHub repository search (unauthenticated, 10 searches a minute) for open-source
  alternatives, read through the README; arXiv (opt-in, one call every 3 s) for studies;
  Wikidata (property P856) for a competitor's official website.
* Each API host has a minimum interval between calls, and a 403/429 answer pauses that
  source (`Retry-After` honoured) instead of retrying it.
* OpenStreetMap for places: Photon geocoding (Nominatim as fallback), then one Overpass query
  for coworking spaces, shared offices, incubators and tech parks in the place's bounding
  box, trying the public mirrors in turn within 80 s.
* Every answer is cached in `search_cache` for `SEARCH_CACHE_TTL_HOURS` (provider `openweb`, `osm`
  or `wikidata`). Reddit, Google and Stack Overflow are not used: their terms forbid automated access without an
  agreement.

**Shared datasets.** `scripts/seed_kb/tech_saas_subset.py` (Y Combinator directory and the
sample startup/SaaS datasets, 760 documents) and `scripts/seed_kb/yelp_subset.py` (Yelp Open
Dataset, needs the local tar) build KB-A documents; `collect.py` adds Wikipedia, arXiv, HN,
GitHub, docs, World Bank and GLEIF. Load them with `ingest.py`. Gap suggestions and the plan
advisor (from `main`) are shown to technical users only; a non-technical specification is
complete without them.

**Results appear as they land.** `AnalysisState.progress_at` is the newest evaluation,
blueprint section or research source of the version. While a run works the project layout
polls every 5 s and `useWhenAnalysisFinishes` reloads an open page whenever `progress_at`
moves (at most every 15 s), so the schema, architecture and other sections show up side by
side with the work. Requirement edits are applied after 8 s without further edits.

**Live analysis** (`ANALYSIS_LIVE_PREVIEW`, on by default; `services/orchestrator/graph.py`).
Three extra steps run on their own threads and database sessions next to the main graph:
`first_sources` (a quick research pass, `RESEARCH_QUICK_*` settings, started with
understanding), `preliminary_evaluation` (fast-tier scores from the knowledge bases and first
sources, `prompt_version` ending `+preliminary`, never used as a baseline or for "evaluated")
and `knowledge_insights` (the enrichment pipeline over the full research: query expansion with
HyDE, top 5 per query, `BAAI/bge-reranker-base` rerank, grounded extraction with exact-quote
references; served by `GET /projects/{id}/enrichment` and shown as "Source insights" on the
Research tab). The main steps join their branch before they start, so the full evaluation is
always the newest. The evaluator scores its two dimension batches, competitors and business
model at the same time; the critique follows the scores.

**Request safety** (`services/scrapers/netguard.py`). The crawler, robots.txt requests and
every redirect hop only reach public http(s) addresses on standard ports: no credentials in
URLs, no host that is or resolves to a loopback, private, link-local or reserved address
(SSRF). The API sets `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, a strict CSP
(docs excepted) and `Cache-Control: no-store` on private data, gzips large JSON, and limits
knowledge search, insights and uploads to 60 requests per minute per client. The web app
sends the same framing, sniffing and referrer headers (`next.config.ts`).

Tests: `tests/test_openweb.py` (discovery mix, topic filter, cache, outage fallback, places,
SSRF, redirect to an internal address, headers), `tests/test_blueprint_api.py` (places table
and citations), `tests/test_orchestration.py` (`progress_at`).
