# QA & Status agent

An admin-only floating panel in the web app ("QA & Status", bottom right) backed by
`/qa-agent` on the product API. It is off by default and costs nothing while off.

## Turning it on

| Where | Variable | Meaning |
| --- | --- | --- |
| root `.env` | `ENABLE_QA_AGENT=true` | Without it every `/qa-agent` route answers 404. |
| root `.env` | `QA_AGENT_ADMIN_EMAILS=you@example.com` | Product accounts allowed in. An active admin portal account with the same email is allowed too; everyone else gets 403 and never sees the panel. |
| root `.env` | `QA_AGENT_WEB_URL`, `QA_AGENT_API_URL` | What the visual test opens and calls (defaults: `:3000`, `:8000`). |
| root `.env` | `PLAYWRIGHT_BROWSERS_PATH` | Only when Chromium was installed outside the default folder. |
| `frontend/.env.local` | `NEXT_PUBLIC_ENABLE_QA_AGENT=true` | Renders the panel. Read at build time: restart `next dev` or rebuild. |

Visual tests need Playwright (in `backend/requirements.txt`) and its browser, once:
`cd backend; .venv\Scripts\python -m playwright install chromium`.

Installing Playwright also lets the research crawler render JavaScript-heavy pages
(`SCRAPER_PLAYWRIGHT_ENABLED`, on by default); set it to `false` to keep plain HTTP fetches.

## Endpoints

- `GET /qa-agent/status[?probe_llm=true]`: API latency, database, vector store (pgvector or
  the `REAL[]` fallback), job mode (inline or Celery workers answering a ping), Groq models,
  429s seen by this process, token budget (yours and all users today), runs of the last 24
  hours, active runs with their steps, recent failures and the slowest steps.
- `POST /qa-agent/visual-test` `{include_pipeline, mobile, wait}` then
  `GET /qa-agent/visual-test/{id}`: headless Chromium in a child process (clean on Windows,
  killed after `QA_AGENT_TIMEOUT_SECONDS`). Steps: sign-in page, sign in and dashboard,
  create a project, optionally Understanding and Research (real model calls), and the
  dashboard and project at 390×844. Each step has a screenshot, console errors, responses
  with status ≥ 400 and layout checks (sideways scroll, elements past the edge, controls
  covering each other). One run at a time; the last five reports stay in memory.
- `POST /qa-agent/analyze-fix`: sends a failed step (or a failed or slow pipeline step) and
  the start of the page's source file to Groq's smart tier and returns `root_cause`,
  `severity`, `ux_or_code_improvements` and `suggested_patch`, validated by a Pydantic
  schema. It never writes a file: the panel shows the patch to copy.

## Test data

Each visual run signs in as a throw-away user `qa-agent-…@qa-test.example.com` named
`[QA_TEST] Visual QA`, with projects titled `[QA_TEST] …`. When the run ends that user is
deleted, and with it (by cascade) its projects, runs, research sources, chunks and
embeddings. QA users older than two hours that a crashed run left behind are swept too.
Only rows with both the QA email domain and the `[QA_TEST]` name are ever deleted.

Code: `backend/app/api/qa_agent.py`, `backend/app/services/visual_qa.py`,
`frontend/components/qa/`, `frontend/lib/qa-agent.ts`; tests in `backend/tests/test_qa_agent.py`.
