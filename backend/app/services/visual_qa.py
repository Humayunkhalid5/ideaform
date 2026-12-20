"""Headless visual QA of the web app for the QA & Status agent (``/qa-agent``).

The suite opens the web app in headless Chromium (Playwright), at 1440x900 and at 390x844,
and walks the core journeys: the sign-in page, signing in, the dashboard, a new project and,
on request, Understanding and Research. Each step records a screenshot, ``console.error``
messages and uncaught page errors, responses with status >= 400, and layout problems
(horizontal scroll, elements past the viewport edge, controls covering each other).

Test data never mixes with real data: the suite signs in as a throw-away user made for the
run (``qa-agent-…@qa-test.example.com``, name ``[QA_TEST] Visual QA``) whose projects are
titled ``[QA_TEST] …``. Deleting that user at the end removes its projects, runs, research
sources, chunks and embeddings by cascade; the API process also sweeps any QA user a crashed
run left behind.

On Windows the browser runs in a child process (``python -m app.services.visual_qa``), so
Playwright gets a fresh event loop of its own and a hung browser can be killed without
touching the API process.

Setup: ``pip install playwright`` then ``python -m playwright install chromium``.
"""

from __future__ import annotations

import argparse
import base64
import json
import logging
import os
import secrets
import subprocess
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

QA_EMAIL_DOMAIN = "qa-test.example.com"
QA_TAG = "[QA_TEST]"
SETUP_HINT = (
    "Playwright is not installed for the API's Python. Run, from backend/: "
    "pip install playwright  then  python -m playwright install chromium"
)
DESKTOP = {"width": 1440, "height": 900}
MOBILE = {"width": 390, "height": 844}
STAGE_TIMEOUT_SECONDS = 420  # one Understanding or Research run
TEST_IDEA = (
    "A mobile app that matches university students with affordable peer tutors, "
    "with verified reviews, in-app scheduling and a small commission per booked session."
)

StepStatus = Literal["passed", "warning", "failed", "skipped"]


# ------------------------------------------------------------------------- report models


class ConsoleEntry(BaseModel):
    type: str  # error | pageerror
    text: str
    url: str | None = None


class NetworkFailure(BaseModel):
    url: str
    method: str = "GET"
    status: int | None = None  # None: the request failed before an answer (DNS, refused)
    error: str | None = None


class LayoutIssue(BaseModel):
    kind: Literal["horizontal_scroll", "offscreen", "overlap"]
    detail: str
    selector: str | None = None


class Screenshot(BaseModel):
    name: str
    viewport: str  # desktop | mobile
    url: str
    data_base64: str  # JPEG
    mime: str = "image/jpeg"


class StepResult(BaseModel):
    name: str
    viewport: str = "desktop"
    status: StepStatus = "passed"
    url: str | None = None
    duration_ms: int = 0
    detail: str | None = None
    console_errors: list[ConsoleEntry] = Field(default_factory=list)
    network_failures: list[NetworkFailure] = Field(default_factory=list)
    layout_issues: list[LayoutIssue] = Field(default_factory=list)
    screenshots: list[Screenshot] = Field(default_factory=list)
    dom_snippet: str | None = None
    pipeline_error: str | None = None


class VisualTestSummary(BaseModel):
    passed: int = 0
    warning: int = 0
    failed: int = 0
    skipped: int = 0


class VisualTestReport(BaseModel):
    id: str
    status: Literal["running", "passed", "warning", "failed", "error"] = "running"
    base_url: str
    include_pipeline: bool = False
    started_at: datetime
    finished_at: datetime | None = None
    steps: list[StepResult] = Field(default_factory=list)
    summary: VisualTestSummary = Field(default_factory=VisualTestSummary)
    cleanup: dict[str, int] = Field(default_factory=dict)
    error: str | None = None
    setup_hint: str | None = None

    def finish(self) -> "VisualTestReport":
        counts = VisualTestSummary()
        for step in self.steps:
            setattr(counts, step.status, getattr(counts, step.status) + 1)
        self.summary = counts
        self.finished_at = datetime.now(timezone.utc)
        if self.status == "running":
            self.status = "failed" if counts.failed else "warning" if counts.warning else "passed"
        return self


class VisualTestOptions(BaseModel):
    base_url: str = "http://localhost:3000"
    api_url: str = "http://localhost:8000"
    include_pipeline: bool = False  # Understanding + Research: real model calls, minutes
    mobile: bool = True


# ------------------------------------------------------------------------- layout checks

# runs in the page; the QA overlay itself ([data-qa-agent]) is left out of every check
LAYOUT_PROBE_JS = r"""
() => {
  const vw = window.innerWidth;
  const doc = document.documentElement;
  const skip = (el) => el.closest('[data-qa-agent]');
  const name = (el) => {
    let s = el.tagName.toLowerCase();
    if (el.id) s += '#' + el.id;
    const cls = (el.getAttribute('class') || '').trim().split(/\s+/).filter(Boolean).slice(0, 2);
    if (cls.length) s += '.' + cls.join('.');
    const label = (el.getAttribute('aria-label') || el.textContent || '').trim().slice(0, 40);
    return label ? `${s} "${label}"` : s;
  };
  const clipped = (el) => {
    for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
      const ox = getComputedStyle(p).overflowX;
      if (ox === 'auto' || ox === 'scroll' || ox === 'hidden' || ox === 'clip') return true;
    }
    return false;
  };
  const visible = (el, r) => {
    if (r.width < 2 || r.height < 2) return false;
    const st = getComputedStyle(el);
    return st.visibility !== 'hidden' && st.display !== 'none' && Number(st.opacity) > 0.05;
  };
  const offscreen = [];
  for (const el of document.body.querySelectorAll('*')) {
    if (offscreen.length >= 8 || skip(el)) continue;
    const r = el.getBoundingClientRect();
    if (!visible(el, r)) continue;
    if (r.right > vw + 2 && !clipped(el)) offscreen.push({ selector: name(el), right: Math.round(r.right) });
  }
  const pinned = (el) => {
    for (let p = el; p && p !== document.body; p = p.parentElement) {
      const pos = getComputedStyle(p).position;
      if (pos === 'fixed' || pos === 'sticky') return true;
    }
    return false;
  };
  const controls = [];
  for (const el of document.body.querySelectorAll('a, button, input, select, textarea, [role="button"]')) {
    if (controls.length >= 250 || skip(el)) continue;
    const r = el.getBoundingClientRect();
    if (!visible(el, r) || r.bottom < 0 || r.top > window.innerHeight) continue;
    controls.push({ el, r, pinned: pinned(el) });
  }
  const overlaps = [];
  for (let i = 0; i < controls.length && overlaps.length < 6; i++) {
    for (let j = i + 1; j < controls.length && overlaps.length < 6; j++) {
      const a = controls[i], b = controls[j];
      if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
      // a button inside a field (show password, clear) shares the field's parent by design
      if (a.el.parentElement === b.el.parentElement) continue;
      // content scrolls under fixed and sticky bars by design
      if (a.pinned !== b.pinned) continue;
      const w = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left);
      const h = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
      if (w <= 0 || h <= 0) continue;
      const smaller = Math.min(a.r.width * a.r.height, b.r.width * b.r.height);
      if ((w * h) / smaller > 0.4) overlaps.push({ a: name(a.el), b: name(b.el), ratio: (w * h) / smaller });
    }
  }
  return { viewport: vw, scrollWidth: doc.scrollWidth, offscreen, overlaps };
}
"""


def layout_issues_from_probe(probe: dict[str, Any]) -> list[LayoutIssue]:
    """Turn the in-page probe's numbers into issues (kept pure so it can be tested)."""
    issues: list[LayoutIssue] = []
    viewport = int(probe.get("viewport") or 0)
    scroll_width = int(probe.get("scrollWidth") or 0)
    if viewport and scroll_width > viewport + 1:
        issues.append(LayoutIssue(
            kind="horizontal_scroll",
            detail=f"The page is {scroll_width}px wide in a {viewport}px viewport, so it scrolls sideways.",
        ))
    for item in probe.get("offscreen") or []:
        issues.append(LayoutIssue(
            kind="offscreen", selector=item.get("selector"),
            detail=f"Ends at {item.get('right')}px, past the {viewport}px viewport edge.",
        ))
    for item in probe.get("overlaps") or []:
        issues.append(LayoutIssue(
            kind="overlap", selector=item.get("a"),
            detail=f"Covers {item.get('b')} ({round(float(item.get('ratio') or 0) * 100)}% of the smaller one).",
        ))
    return issues


def is_ignorable_request(url: str, error: str | None = None) -> bool:
    """Navigation aborts, dev-server streams and the QA agent's own calls are not app failures."""
    if error and "ERR_ABORTED" in error:
        return True
    return any(part in url for part in ("/qa-agent/", "/_next/webpack-hmr", "__nextjs", "favicon.ico"))


def classify_step(step: StepResult) -> StepStatus:
    """failed: the step broke, an uncaught error or a 5xx; warning: 4xx or layout issues."""
    if step.status in ("failed", "skipped"):
        return step.status
    if step.console_errors or any((n.status or 500) >= 500 for n in step.network_failures):
        return "failed"
    if step.network_failures or step.layout_issues:
        return "warning"
    return "passed"


# ------------------------------------------------------------------------- QA test data


def create_qa_user(db) -> tuple[Any, str]:
    """A throw-away product user for one run, and its password (never stored in clear)."""
    from app.core.security import hash_password
    from app.models.billing import Plan
    from app.models.user import User
    from sqlalchemy import select

    password = secrets.token_urlsafe(18)
    free = db.scalar(select(Plan).where(Plan.key == "free"))
    user = User(
        email=f"qa-agent-{uuid.uuid4().hex[:10]}@{QA_EMAIL_DOMAIN}",
        password_hash=hash_password(password),
        full_name=f"{QA_TAG} Visual QA",
        plan_id=free.id if free else None,
        # wall clock, not the transaction's start: cleanup compares it with the run's start
        created_at=datetime.now(timezone.utc),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user, password


STALE_AFTER = timedelta(hours=2)


def cleanup_qa_records(db, created_after: datetime | None = None) -> dict[str, int]:
    """Delete QA test users (and by cascade their projects, runs, sources, embeddings).

    Removes the users made since ``created_after`` (this run's) plus any older than
    ``STALE_AFTER`` that a crashed run left behind, never a QA user another run is using.
    Only rows that carry both QA markers are touched: the QA email domain and the
    ``[QA_TEST]`` name, so no real account can match.
    """
    from sqlalchemy import func, or_, select

    from app.models.project import Project
    from app.models.user import User

    stale = datetime.now(timezone.utc) - STALE_AFTER
    when = [User.created_at < stale]
    if created_after is not None:
        when.append(User.created_at >= created_after)
    users = db.scalars(
        select(User)
        .where(User.email.like(f"qa-agent-%@{QA_EMAIL_DOMAIN}"))
        .where(User.full_name.like(f"{QA_TAG}%"))
        .where(or_(*when))
    ).all()
    if not users:
        return {"users": 0, "projects": 0}
    ids = [u.id for u in users]
    projects = int(db.scalar(select(func.count()).select_from(Project).where(Project.user_id.in_(ids))) or 0)
    for user in users:
        db.delete(user)
    db.commit()
    return {"users": len(ids), "projects": projects}


# ------------------------------------------------------------------------- the suite


class _Recorder:
    """Collects console, page errors and failed responses for whichever step is running."""

    def __init__(self) -> None:
        self.step: StepResult | None = None

    def attach(self, page) -> None:
        page.on("console", self._console)
        page.on("pageerror", self._page_error)
        page.on("response", self._response)
        page.on("requestfailed", self._request_failed)

    def _console(self, message) -> None:
        if self.step is None or message.type != "error":
            return
        text = message.text or ""
        # Chrome logs every 4xx/5xx as "Failed to load resource": the response handler has it
        if text.startswith("Failed to load resource") or "/qa-agent/" in text:
            return
        location = getattr(message, "location", None) or {}
        self.step.console_errors.append(ConsoleEntry(type="error", text=text[:1000], url=location.get("url")))

    def _page_error(self, error) -> None:
        if self.step is not None:
            self.step.console_errors.append(ConsoleEntry(type="pageerror", text=str(error)[:1000]))

    def _response(self, response) -> None:
        if self.step is None or response.status < 400 or is_ignorable_request(response.url):
            return
        self.step.network_failures.append(
            NetworkFailure(url=response.url[:500], method=response.request.method, status=response.status)
        )

    def _request_failed(self, request) -> None:
        error = request.failure or ""
        if self.step is None or is_ignorable_request(request.url, error):
            return
        self.step.network_failures.append(NetworkFailure(url=request.url[:500], method=request.method, error=error[:200]))


def _shot(page, name: str, viewport: str) -> Screenshot:
    data = page.screenshot(type="jpeg", quality=55, full_page=False)
    return Screenshot(name=name, viewport=viewport, url=page.url, data_base64=base64.b64encode(data).decode())


def _dom_snippet(page) -> str | None:
    try:
        return page.evaluate(
            "() => (document.querySelector('main') || document.body).outerHTML.slice(0, 3000)"
        )
    except Exception:  # noqa: BLE001 - the page may be gone
        return None


def _settle(page) -> None:
    try:
        page.wait_for_load_state("networkidle", timeout=12_000)
    except Exception:  # noqa: BLE001 - polling pages never go fully idle
        pass
    page.wait_for_timeout(600)


def _run_step(report: VisualTestReport, recorder: _Recorder, name: str, viewport: str, page,
              body: Callable[[StepResult], None]) -> StepResult:
    step = StepResult(name=name, viewport=viewport)
    report.steps.append(step)
    recorder.step = step
    started = time.perf_counter()
    try:
        body(step)
        _settle(page)
        step.layout_issues = layout_issues_from_probe(page.evaluate(LAYOUT_PROBE_JS))
        step.screenshots.append(_shot(page, name, viewport))
    except Exception as exc:  # noqa: BLE001 - one broken step must not end the run
        step.status = "failed"
        step.detail = (step.detail + " " if step.detail else "") + f"{type(exc).__name__}: {str(exc)[:600]}"
        step.dom_snippet = _dom_snippet(page)
        try:
            step.screenshots.append(_shot(page, name, viewport))
        except Exception:  # noqa: BLE001
            pass
    finally:
        step.url = page.url
        step.duration_ms = int((time.perf_counter() - started) * 1000)
        recorder.step = None
    step.status = classify_step(step)
    if step.status == "failed" and step.dom_snippet is None:
        step.dom_snippet = _dom_snippet(page)
    return step


def _wait_for_run(api, run_id: str) -> dict:
    deadline = time.time() + STAGE_TIMEOUT_SECONDS
    while True:
        run = api.get(f"/runs/{run_id}").json()
        if run.get("status") in ("succeeded", "failed"):
            return run
        if time.time() > deadline:
            raise TimeoutError(f"run {run_id} still {run.get('status')} after {STAGE_TIMEOUT_SECONDS}s")
        time.sleep(3)


def _pipeline_error(run: dict) -> str | None:
    errors = [f"{s.get('agent_name')}: {s.get('error_message')}" for s in run.get("steps") or []
              if s.get("error_message")]
    if run.get("error_message"):
        errors.insert(0, f"{run.get('agent_name')}: {run['error_message']}")
    return "\n".join(errors)[:2000] or None


def run_suite(options: VisualTestOptions, report_id: str | None = None) -> VisualTestReport:
    """Run every journey and return the report. Creates and always removes its QA user."""
    report = VisualTestReport(
        id=report_id or uuid.uuid4().hex[:12], base_url=options.base_url,
        include_pipeline=options.include_pipeline, started_at=datetime.now(timezone.utc),
    )
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        report.status, report.error, report.setup_hint = "error", "Playwright is not installed.", SETUP_HINT
        return report.finish()

    import httpx

    from app.core.security import create_access_token
    from app.db.session import SessionLocal

    base = options.base_url.rstrip("/")
    with SessionLocal() as db:
        cleanup_qa_records(db)  # stale users a crashed run left behind
        user, password = create_qa_user(db)
        email, token = user.email, create_access_token(str(user.id), user.token_version or 0)

    api = httpx.Client(base_url=options.api_url.rstrip("/"), timeout=600,
                       headers={"Authorization": f"Bearer {token}"})
    project_id: str | None = None
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                desktop = browser.new_context(viewport=DESKTOP)
                page = desktop.new_page()
                recorder = _Recorder()
                recorder.attach(page)

                def sign_in_page(step: StepResult) -> None:
                    page.goto(f"{base}/login", wait_until="domcontentloaded", timeout=45_000)
                    page.wait_for_selector("#email", timeout=20_000)

                def sign_in(step: StepResult) -> None:
                    page.fill("#email", email)
                    page.fill("#password", password)
                    page.click("button[type=submit]")
                    page.wait_for_url("**/dashboard**", timeout=30_000)
                    page.wait_for_selector("main", timeout=20_000)

                _run_step(report, recorder, "Sign-in page loads", "desktop", page, sign_in_page)
                signed_in = _run_step(report, recorder, "Sign in and open the dashboard", "desktop", page, sign_in)

                def new_project(step: StepResult) -> None:
                    nonlocal project_id
                    r = api.post("/projects", json={"title": f"{QA_TAG} Campus tutor finder", "idea_text": TEST_IDEA,
                                                    "category": "business", "location": "Lahore, Pakistan"})
                    if r.status_code != 201:
                        raise RuntimeError(f"POST /projects answered {r.status_code}: {r.text[:300]}")
                    project_id = r.json()["id"]
                    page.goto(f"{base}/projects/{project_id}", wait_until="domcontentloaded", timeout=45_000)
                    page.wait_for_selector("main", timeout=20_000)

                if signed_in.status != "failed":
                    _run_step(report, recorder, "Create a test project", "desktop", page, new_project)

                if options.include_pipeline and project_id:
                    def understanding(step: StepResult) -> None:
                        r = api.post(f"/projects/{project_id}/understand")
                        if r.status_code != 202:
                            raise RuntimeError(f"POST /understand answered {r.status_code}: {r.text[:300]}")
                        run = _wait_for_run(api, r.json()["run_id"])
                        step.pipeline_error = _pipeline_error(run)
                        if run["status"] != "succeeded":
                            raise RuntimeError("Understanding run failed")
                        requirements = api.get(f"/projects/{project_id}/requirements").json()
                        page.goto(f"{base}/projects/{project_id}/understand", wait_until="domcontentloaded")
                        _settle(page)
                        step.detail = f"{len(requirements)} requirements extracted."
                        if not requirements:
                            raise RuntimeError("Understanding finished with no requirements")
                        text = page.inner_text("main")
                        first = requirements[0]["description"][:40]
                        if first not in text:
                            raise RuntimeError(f"Requirement not shown on the page: {first!r}")

                    def research(step: StepResult) -> None:
                        r = api.post(f"/projects/{project_id}/research", json={})
                        if r.status_code != 202:
                            raise RuntimeError(f"POST /research answered {r.status_code}: {r.text[:300]}")
                        run = _wait_for_run(api, r.json()["run_id"])
                        step.pipeline_error = _pipeline_error(run)
                        if run["status"] != "succeeded":
                            raise RuntimeError("Research run failed")
                        sources = api.get(f"/projects/{project_id}/sources").json()
                        page.goto(f"{base}/projects/{project_id}/research", wait_until="domcontentloaded")
                        _settle(page)
                        cards = page.locator("[data-testid=source-card]").count()
                        # verified flags appear once the sources API returns them
                        verified = sum(1 for s in sources if s.get("verified"))
                        # quoted excerpts render as “…” (evidence under requirements and passages)
                        quotes = int(page.evaluate(
                            "() => (document.querySelector('main')?.textContent.match(/\u201c/g) || []).length"))
                        step.detail = (f"{len(sources)} sources, {cards} source cards shown, "
                                       f"{quotes} quoted excerpts shown, {verified} verified sources.")
                        if not sources or cards == 0:
                            raise RuntimeError("Research finished but no source cards are shown")
                        if quotes == 0:
                            raise RuntimeError("Research finished but no quoted evidence is shown")
                        empty = page.locator("[data-testid=source-card]").evaluate_all(
                            # textContent: cards still waiting for their reveal animation have no innerText
                            "els => els.filter(e => (e.textContent || '').trim().length < 20).length")
                        if empty:
                            raise RuntimeError(f"{empty} source cards have no content")

                    under = _run_step(report, recorder, "Run Understanding", "desktop", page, understanding)
                    if under.status != "failed":
                        _run_step(report, recorder, "Run Research and check evidence", "desktop", page, research)
                    else:
                        report.steps.append(StepResult(name="Run Research and check evidence", status="skipped",
                                                       detail="Skipped: Understanding failed."))

                if options.mobile:
                    mobile = browser.new_context(viewport=MOBILE, is_mobile=True, has_touch=True)
                    mobile.add_init_script(f"window.localStorage.setItem('ideaform_token', {json.dumps(token)})")
                    mpage = mobile.new_page()
                    mrec = _Recorder()
                    mrec.attach(mpage)

                    def open_path(path: str):
                        def body(step: StepResult) -> None:
                            mpage.goto(f"{base}{path}", wait_until="domcontentloaded", timeout=45_000)
                            mpage.wait_for_selector("main", timeout=20_000)
                        return body

                    _run_step(report, mrec, "Mobile: dashboard layout", "mobile", mpage, open_path("/dashboard"))
                    if project_id:
                        _run_step(report, mrec, "Mobile: project layout", "mobile", mpage,
                                  open_path(f"/projects/{project_id}"))
                    mobile.close()
                desktop.close()
            finally:
                browser.close()
    except Exception as exc:  # noqa: BLE001 - the browser could not start, etc.
        report.status = "error"
        report.error = f"{type(exc).__name__}: {str(exc)[:800]}"
        if "Executable doesn't exist" in str(exc) or "playwright install" in str(exc):
            report.setup_hint = SETUP_HINT
    finally:
        api.close()
        with SessionLocal() as db:
            report.cleanup = cleanup_qa_records(db, created_after=report.started_at)
    return report.finish()


# ------------------------------------------------------------------------- child process


def run_in_subprocess(options: VisualTestOptions, report_id: str, report_dir: Path,
                      timeout_seconds: int) -> VisualTestReport:
    """Run the suite in a child Python process and read its report back."""
    report_dir.mkdir(parents=True, exist_ok=True)
    out = report_dir / f"{report_id}.json"
    backend_dir = Path(__file__).resolve().parents[2]
    command = [sys.executable, "-m", "app.services.visual_qa", "--out", str(out), "--id", report_id,
               "--base-url", options.base_url, "--api-url", options.api_url]
    if options.include_pipeline:
        command.append("--pipeline")
    if not options.mobile:
        command.append("--no-mobile")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    from app.config import get_settings

    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    browsers = get_settings().playwright_browsers_path
    if browsers:
        env["PLAYWRIGHT_BROWSERS_PATH"] = browsers
    failed = VisualTestReport(id=report_id, base_url=options.base_url, include_pipeline=options.include_pipeline,
                              started_at=datetime.now(timezone.utc), status="error")
    try:
        done = subprocess.run(command, cwd=backend_dir, capture_output=True,
                              timeout=timeout_seconds, creationflags=flags, env=env,
                              encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:  # subprocess.run kills the child on timeout
        failed.error = f"The visual test did not finish within {timeout_seconds} seconds and was stopped."
        return _sweep(failed).finish()
    if out.exists():
        try:
            return VisualTestReport.model_validate_json(out.read_text(encoding="utf-8"))
        except ValueError as exc:
            failed.error = f"Unreadable report: {exc}"
        finally:
            out.unlink(missing_ok=True)  # the API keeps the report in memory
    else:
        failed.error = (done.stderr or done.stdout or "The visual test process exited without a report.")[-1500:]
    return _sweep(failed).finish()


def _sweep(report: VisualTestReport) -> VisualTestReport:
    from app.db.session import SessionLocal

    try:
        with SessionLocal() as db:
            report.cleanup = cleanup_qa_records(db, created_after=report.started_at)
    except Exception as exc:  # noqa: BLE001
        logger.warning("could not remove QA test records: %s", exc)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="IdeaForm visual QA suite")
    parser.add_argument("--out", required=True)
    parser.add_argument("--id")
    parser.add_argument("--base-url", default="http://localhost:3000")
    parser.add_argument("--api-url", default="http://localhost:8000")
    parser.add_argument("--pipeline", action="store_true")
    parser.add_argument("--no-mobile", action="store_true")
    args = parser.parse_args(argv)
    options = VisualTestOptions(base_url=args.base_url, api_url=args.api_url,
                                include_pipeline=args.pipeline, mobile=not args.no_mobile)
    report = run_suite(options, report_id=args.id)
    Path(args.out).write_text(report.model_dump_json(), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
