"""Full-analysis orchestrator (architecture.md 6, AI_DESIGN 6.7): one submission runs the
whole pipeline as a LangGraph ``StateGraph`` over a shared ``ProjectState``.

Live analysis: no tab waits blank for the step before it. Next to the main graph, small
branches start as soon as what they read exists, and each one is replaced by the full step
when that lands:

    t=0             understanding ............ | first sources (research from the idea text)
    understood      research (full) .......... | preliminary scores (fast tier, KB-A/B + first
                                               |   sources) + reports | UI/UX + architecture
    researched      evaluation (full, replaces the preliminary one) -> ...

    understand -> research -> evaluate -> validate_evidence -+-> improve -> build (side by side):
                                 ^                            |               business
                                 +---- retry once ------------+               product_design (UI/UX)
                                                                              technical_architect
                                                                              documentation (PRD, roadmap,
                                                                                launch plan, then reports)

* A step that needs another step's output waits for it (research needs the specification,
  the evaluation needs the research, every document needs the evaluation). Steps that do not
  depend on each other run side by side in ``build``, each on its own database session, and
  each section is saved as soon as it is done, so the pages fill in while the others work.

* ``improve`` runs only for non-technical projects: IdeaForm applies its own improvement plan
  (built from the NLP specification and the RAG evidence) and re-evaluates, for a few rounds,
  then the best version is used for the blueprint and the reports.

* Every agent step gets its own ``agent_runs`` row (``parent_run_id`` = the analysis run) with
  status, model, prompt version, tokens, timing and errors, so the UI can show progress.
* After each step its output is checked against the expected shape (schema validation). A
  failed or invalid step is retried once; if it fails again the pipeline continues and the
  step is listed in ``low_confidence`` (understanding is the only step that stops the run,
  because everything after it depends on the structured idea).
* After the evaluation, evidence validation re-checks every citation and claim label. Broken
  references send the graph back to the evaluation once; thin evidence is flagged.
* The project's help level decides how far the run goes; token and wall-clock budgets stop
  it early (remaining steps are marked skipped, finished work is kept).
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.agent import AgentRun, ProjectArtifact
from app.models.evaluation import DIMENSIONS, Evaluation
from app.models.project import Project, ProjectVersion
from app.schemas.blueprint import BLUEPRINT_TYPES, applicable_types
from app.services import run_events

logger = logging.getLogger(__name__)

STEPS = (
    "understanding", "first_sources", "research", "knowledge_insights", "preliminary_evaluation", "evaluation",
    "evidence_validation", "improvement", "business", "product_design", "technical_architect",
    "documentation",
)
STEP_LABELS = {
    "understanding": "Understanding",
    "first_sources": "First sources",
    "research": "Research",
    "knowledge_insights": "Source insights",
    "preliminary_evaluation": "Preliminary scores",
    "evaluation": "Evaluation",
    "evidence_validation": "Evidence validation",
    "improvement": "Improvement loop",
    "business": "Business",
    "product_design": "UI/UX design",
    "technical_architect": "Architecture",
    "documentation": "Documentation",
}
# which steps each help level runs (HELP_LEVELS in models/project.py)
DEPTH_STEPS = {
    "evaluate": {"understanding", "preliminary_evaluation", "evaluation", "evidence_validation", "improvement",
                 "business", "documentation"},
    "research": {"understanding", "first_sources", "research", "knowledge_insights", "preliminary_evaluation",
                 "evaluation", "evidence_validation", "improvement", "business", "documentation"},
    "blueprint": set(STEPS),
    "everything": set(STEPS),
}
MAX_EVALUATION_RETRIES = 1


class ProjectState(TypedDict, total=False):
    """Shared state passed between nodes (architecture.md 6)."""

    project_id: str
    version_id: str
    depth: str
    category: str
    idea_summary: str
    requirements: int
    sources: int
    evidence: int
    evaluation_id: str
    overall_score: int | None
    business_model: bool
    artifacts: dict[str, int]
    steps: dict[str, dict]
    low_confidence: list[str]
    notices: list[str]
    errors: list[str]
    evaluation_retries: int
    evidence_issues: list[str]
    evaluation_reused: bool
    stopped: str | None
    status: str
    improvement_rounds: list[dict]
    resume: bool  # finish an earlier analysis: skip work that already exists for this version
    refresh: bool  # the user changed the spec: keep research, redo evaluation and blueprint


def ordered_steps(steps: dict[str, dict]) -> list[dict]:
    """Steps as a list in pipeline order (JSONB does not keep dict key order)."""
    return [{"step": name, **steps[name]} for name in STEPS if name in steps]


class StepInvalid(RuntimeError):
    """The step finished but its output failed validation."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Orchestrator:
    def __init__(self, db: Session, parent: AgentRun, *, provider=None, search_provider=None,
                 crawler_factory=None) -> None:
        self.db = db
        self.parent = parent
        self._parent_id = parent.id  # worker threads use the id, never this session's row
        self.provider = provider
        self.search_provider = search_provider
        self.crawler_factory = crawler_factory
        self.started = time.monotonic()
        self.settings = get_settings()
        # side-by-side steps share one live view of the run (see ``build_side_by_side``)
        self._live: dict | None = None
        self._lock: threading.Lock | None = None
        self._reports_after: threading.Event | None = None
        # the design sections that need no scores are built while research runs (see
        # ``start_early_design``); the run waits for them before the final build
        self._design_pool: ThreadPoolExecutor | None = None
        self._design: Future | None = None
        self._design_version: uuid.UUID | None = None
        # live branches (``start_live``): first sources while understanding, preliminary scores
        # while research; each is joined before the step that replaces it
        self._branches: dict[str, Future] = {}

    # ------------------------------------------------------------ helpers

    def project_version(self) -> tuple[Project, ProjectVersion]:
        project = self.db.get(Project, self.parent.project_id)
        version = self.db.get(ProjectVersion, self.parent.version_id)
        return project, version

    def tokens_used(self) -> int:
        total = self.db.scalar(
            select(func.coalesce(func.sum(func.coalesce(AgentRun.tokens_in, 0) + func.coalesce(AgentRun.tokens_out, 0)), 0))
            .where(AgentRun.parent_run_id == self.parent.id)
        )
        return int(total or 0)

    def budgets(self) -> tuple[int, int]:
        """Token and time budget of this run; a non-technical run also pays for its improvement rounds."""
        tokens, seconds = self.settings.analysis_token_budget, self.settings.analysis_max_seconds
        project = self.db.get(Project, self.parent.project_id)
        if project is not None and project.expertise == "non_technical" and self.settings.auto_improve_rounds > 0:
            tokens += self.settings.auto_improve_token_budget
            seconds += self.settings.auto_improve_max_seconds
        return tokens, seconds

    def over_budget(self) -> str | None:
        tokens, seconds = self.budgets()
        if self.tokens_used() >= tokens:
            return f"token budget of {tokens:,} reached"
        if time.monotonic() - self.started >= seconds:
            return f"time budget of {seconds} s reached"
        return None

    def _save_progress(self, state: ProjectState) -> None:
        """Mirror the state on the parent run so GET /runs/{id} shows live progress."""
        if self._live is not None and self._lock is not None:
            # a side-by-side step: merge its steps into the shared view, never overwrite others'
            with self._lock:
                self._live["steps"].update(state.get("steps", {}))
                for key in ("low_confidence", "notices", "errors"):
                    for item in state.get(key, []):
                        if item not in self._live[key]:
                            self._live[key].append(item)
                merged = {**state, "steps": dict(self._live["steps"])}
                for key in ("low_confidence", "notices", "errors"):
                    merged[key] = list(self._live[key])
                self._write_progress(merged)
            return
        self._write_progress(state)

    def _write_progress(self, state: ProjectState) -> None:
        parent = self.db.get(AgentRun, self.parent.id)
        parent.output_ref = {
            "steps": ordered_steps(state.get("steps", {})),
            "low_confidence": state.get("low_confidence", []),
            "notices": state.get("notices", []),
            "errors": state.get("errors", []),
            "depth": state.get("depth"),
            "tokens": self.tokens_used(),
            "seconds": round(time.monotonic() - self.started, 1),
        }
        self.db.commit()
        run_events.notify(self._parent_id)  # open /runs/{id}/stream connections read it now

    def run_step(self, state: ProjectState, step: str, call: Callable[[uuid.UUID], Any],
                 check: Callable[[Any], list[str]], *, retries: int = 1) -> tuple[Any, dict]:
        """Run one agent step with its own tracked run, validation and one retry."""
        steps = dict(state.get("steps", {}))
        last_error = "unknown error"
        record: dict = {}
        for attempt in range(1, retries + 2):
            project, version = self.project_version()
            child = AgentRun(
                project_id=project.id,
                version_id=version.id,
                agent_name=step,
                status="queued",
                parent_run_id=self.parent.id,
                input_ref={"version_id": str(version.id), "attempt": attempt, "orchestrated": True},
            )
            self.db.add(child)
            self.db.commit()
            steps[step] = {"status": "running", "run_id": str(child.id), "attempt": attempt,
                           "label": STEP_LABELS[step]}
            self._save_progress({**state, "steps": steps})
            started = time.monotonic()
            try:
                output = call(child.id)
                issues = check(output)
                if issues:
                    raise StepInvalid("; ".join(issues))
                child = self.db.get(AgentRun, child.id)
                if child.status in ("queued", "running"):
                    child.status = "succeeded"
                    child.started_at = child.started_at or _utcnow()
                    child.finished_at = _utcnow()
                    child.output_ref = child.output_ref or (output if isinstance(output, dict) else None)
                    self.db.commit()
                record = {"status": "succeeded", "run_id": str(child.id), "attempt": attempt,
                          "label": STEP_LABELS[step], "seconds": round(time.monotonic() - started, 1)}
                steps[step] = record
                return output, {**state, "steps": steps}
            except Exception as exc:  # noqa: BLE001 - recorded, retried, then flagged
                self.db.rollback()
                last_error = str(exc)[:500]
                logger.warning("step %s attempt %s failed: %s", step, attempt, last_error)
                failed = self.db.get(AgentRun, child.id)
                if failed is not None:
                    failed.status = "failed"
                    failed.finished_at = _utcnow()
                    prefix = "validation: " if isinstance(exc, StepInvalid) else ""
                    failed.error_message = (failed.error_message or f"{prefix}{last_error}")[:2_000]
                    self.db.commit()
                project, _ = self.project_version()
                if project.status == "failed" and project.current_version_id:
                    version = self.db.get(ProjectVersion, project.current_version_id)
                    project.status = "analysing" if version and version.structured_idea else project.status
                    self.db.commit()
        record = {"status": "failed", "run_id": steps.get(step, {}).get("run_id"), "attempt": retries + 1,
                  "label": STEP_LABELS[step], "error": last_error}
        steps[step] = record
        flagged = list(state.get("low_confidence", [])) + [step]
        errors = list(state.get("errors", [])) + [f"{STEP_LABELS[step]}: {last_error}"]
        out = {**state, "steps": steps, "low_confidence": flagged, "errors": errors}
        if "daily token limit" in last_error.lower():
            # nothing after this can run today: stop instead of failing every later step
            out["stopped"] = "the AI provider's daily token limit is used up; run the analysis again tomorrow"
            out["notices"] = list(state.get("notices", [])) + [
                "Stopped early: the AI provider's daily token limit is used up. Finished steps are kept; "
                "run the full analysis again after the limit resets to complete the rest."
            ]
        return None, out

    def skip(self, state: ProjectState, step: str, reason: str) -> ProjectState:
        steps = dict(state.get("steps", {}))
        steps[step] = {"status": "skipped", "label": STEP_LABELS[step], "reason": reason}
        return {**state, "steps": steps}

    # ------------------------------------------------------------ nodes

    def understand(self, state: ProjectState) -> ProjectState:
        from app.services.nlp.pipeline import run_understanding

        state = self.start_first_sources(state)  # research starts with the founder's words
        project, version = self.project_version()
        # an update for a non-technical project rebuilds IdeaForm's own specification too, so a
        # change (e.g. a new location) reaches the brief and requirements, not only the outputs
        rebuild = bool(state.get("refresh")) and project.expertise == "non_technical"
        if version.structured_idea and not rebuild:
            state = self.skip(state, "understanding", "already understood (reused, no tokens)")
        else:
            def check(out) -> list[str]:
                _, v = self.project_version()
                self.db.refresh(v)
                return [] if v.structured_idea else ["no structured idea was stored"]

            _, state = self.run_step(state, "understanding", lambda rid: run_understanding(self.db, project.id, rid), check)
            if state["steps"]["understanding"]["status"] == "failed":
                return {**state, "stopped": "understanding failed, so nothing after it can run"}
        project, version = self.project_version()
        self.db.refresh(version)
        s = version.structured_idea or {}
        if state.get("stopped"):
            return state
        if (s.get("clarity") or {}).get("vague"):
            state = {
                **state,
                "low_confidence": list(state.get("low_confidence", [])) + ["understanding"],
                "notices": list(state.get("notices", [])) + [
                    "The idea is vague, so every later step rests on assumptions. Answer the clarifying "
                    "questions on the Understanding tab and run the analysis again."
                ],
            }
        out: ProjectState = {
            **state,
            "category": s.get("category") or project.category,
            "idea_summary": (s.get("problem") or version.idea_text)[:300],
        }
        # the design sections wait for no score: start them now, while research runs, and give
        # the Evaluation tab quick scores from what is already known
        out = self.start_early_design(out)
        return self.start_preliminary_evaluation(out)

    def research(self, state: ProjectState) -> ProjectState:
        from app.models.research import ResearchSource
        from app.services.research.agent import run_research

        state = self.join_branch(state, "first_sources")  # never two crawls into one project at once
        project, _ = self.project_version()
        if state.get("resume") or state.get("refresh"):
            existing = self.db.scalar(
                select(func.count()).select_from(ResearchSource)
                .where(ResearchSource.project_id == project.id, ResearchSource.kb == "C")
            ) or 0
            if existing:
                return {**self.skip(state, "research", f"already researched ({existing} sources reused)"),
                        "sources": int(existing)}

        def call(rid):
            return run_research(self.db, project.id, rid, provider=self.search_provider,
                                crawler_factory=self.crawler_factory)

        out, state = self.run_step(state, "research", call, lambda out: [] if isinstance(out, dict) else ["no result"])
        if out is not None:
            stored = int(out.get("sources_stored") or out.get("sources") or out.get("stored") or 0)
            state = {**state, "sources": stored}
            if stored == 0:
                notices = list(state.get("notices", [])) + [
                    "Research stored no new sources; the evaluation relies on the knowledge bases and uploads."
                ]
                state = {**state, "notices": notices, "low_confidence": list(state.get("low_confidence", [])) + ["research"]}
        # what the sources say, with exact quotes, worked out next to the evaluation
        return self.start_knowledge_insights(state)

    def evaluate(self, state: ProjectState) -> ProjectState:
        from app.services.evaluation.agent import run_evaluation

        # the full evaluation must be stored after the preliminary one, so it is the one shown
        state = self.join_branch(state, "preliminary_evaluation")
        project, _ = self.project_version()

        def check(out) -> list[str]:
            evaluation = self.db.get(Evaluation, uuid.UUID(out["evaluation_id"])) if out else None
            if evaluation is None:
                return ["no evaluation was stored"]
            got = {d.dimension: d.score for d in evaluation.dimensions}
            issues = [f"dimension {k} missing" for k in DIMENSIONS if k not in got]
            issues += [f"{k} score {v} outside 0-100" for k, v in got.items() if not 0 <= v <= 100]
            return issues

        if state.get("resume"):
            from app.services.evaluation.agent import latest_evaluation

            _, version = self.project_version()
            done = latest_evaluation(self.db, version.id, final_only=True)
            if done is not None:
                return {**self.skip(state, "evaluation", "already evaluated (reused)"),
                        "evaluation_id": str(done.id), "overall_score": done.overall_score,
                        "evidence": len(done.evidence or []), "evaluation_reused": True}
        kwargs = {"provider": self.provider} if self.provider else {}
        out, state = self.run_step(state, "evaluation", lambda rid: run_evaluation(self.db, project.id, rid, **kwargs), check)
        if out is None:
            return state
        return {**state, "evaluation_id": out["evaluation_id"], "overall_score": out.get("overall_score"),
                "evidence": int(out.get("evidence") or 0)}

    def validate_evidence(self, state: ProjectState) -> ProjectState:
        """Evidence validation node (AI_DESIGN 6.7): citations exist, facts are cited."""
        from app.services.evaluation.agent import MIN_EVIDENCE

        if not state.get("evaluation_id"):
            return self.skip(state, "evidence_validation", "no evaluation to validate")

        def call(_rid):
            evaluation = self.db.get(Evaluation, uuid.UUID(state["evaluation_id"]))
            valid = {e.get("id") for e in (evaluation.evidence or []) if isinstance(e, dict)}
            broken, uncited = [], []
            for d in evaluation.dimensions:
                broken += [f"{d.dimension}:{ref}" for ref in (d.evidence_ids or []) if ref not in valid]
                for c in d.claims or []:
                    if isinstance(c, dict) and c.get("label") == "verified_fact":
                        refs = c.get("evidence_ids") or []
                        if not refs:
                            uncited.append(d.dimension)
                        broken += [f"{d.dimension}:{r}" for r in refs if r not in valid]
            return {"evidence": len(valid), "broken_references": broken, "uncited_facts": uncited,
                    "thin_evidence": len(valid) < MIN_EVIDENCE}

        out, state = self.run_step(state, "evidence_validation", call, lambda out: [], retries=0)
        issues = (out or {}).get("broken_references", []) + [f"uncited fact in {d}" for d in (out or {}).get("uncited_facts", [])]
        state = {**state, "evidence_issues": issues}
        if out and out.get("thin_evidence") and "evaluation" not in state.get("low_confidence", []):
            state = {
                **state,
                "low_confidence": list(state.get("low_confidence", [])) + ["evaluation"],
                "notices": list(state.get("notices", [])) + [
                    f"Only {out['evidence']} evidence passages were found, so the scores are low confidence."
                ],
            }
        return state

    def business(self, state: ProjectState) -> ProjectState:
        """Business Agent: make sure the evaluation carries a business model (rebuild once if not)."""
        if not state.get("evaluation_id"):
            return self.skip(state, "business", "no evaluation")

        def call(rid):
            from app.services.evaluation import evaluator
            from app.services.evaluation.evidence import EvidenceItem, EvidenceSet, validate_ids_on
            from app.services.llm import get_llm

            evaluation = self.db.get(Evaluation, uuid.UUID(state["evaluation_id"]))
            if evaluation.business_model:
                return {"business_model": "from evaluation", "reused": True}
            project, version = self.project_version()
            run = self.db.get(AgentRun, rid)
            run.status, run.started_at = "running", _utcnow()
            self.db.commit()
            items = [
                EvidenceItem(id=e["id"], chunk_id=str(e.get("chunk_id") or ""), source_id=str(e.get("source_id") or ""),
                             kb=e.get("kb") or "C", title=e.get("title"), url=e.get("url"),
                             publisher=e.get("publisher"), published_at=e.get("published_at"),
                             content=e.get("snippet") or "")
                for e in (evaluation.evidence or []) if isinstance(e, dict) and e.get("id")
            ]
            evidence = EvidenceSet(items=items, groups={"business_model": [i.id for i in items]})
            usage = evaluator.Usage()
            idea = evaluator.idea_block(project.title, version.structured_idea, version.idea_text)
            result = evaluator.analyse_business(self.provider or get_llm(), idea, evidence, usage)
            validate_ids_on([result], evidence)
            evaluation.business_model = result.model_dump()
            run.model_name, run.tokens_in, run.tokens_out = usage.model, usage.tokens_in, usage.tokens_out
            self.db.commit()
            return {"business_model": "rebuilt"}

        def check(out) -> list[str]:
            evaluation = self.db.get(Evaluation, uuid.UUID(state["evaluation_id"]))
            self.db.refresh(evaluation)
            bm = evaluation.business_model or {}
            return [] if bm.get("value_proposition") or bm.get("revenue_streams") else ["business model is empty"]

        out, state = self.run_step(state, "business", call, check)
        return {**state, "business_model": out is not None}

    def _blueprint(self, state: ProjectState, step: str, types: list[str]) -> ProjectState:
        from app.services.blueprint.agent import latest_artifacts, run_blueprint

        project, version = self.project_version()
        kwargs = {"provider": self.provider} if self.provider else {}
        if state.get("resume"):
            have = latest_artifacts(self.db, version.id)
            types = [t for t in types if t not in have]
            if not types:
                return self.skip(state, step, "already generated (reused)")
        elif state.get("refresh"):
            have = latest_artifacts(self.db, version.id)
            types = [t for t in types if not (t in have and have[t].edited_by_user)]
            if not types:
                return self.skip(state, step, "edited by you, kept as it is")
        # a section built or attempted earlier in this same run is not redone (early design)
        built_now = set((state.get("artifacts") or {}).keys())
        types = [t for t in types if t not in built_now]
        if not types or (state.get("steps") or {}).get(step, {}).get("status") in ("succeeded", "failed"):
            return self.skip(state, step, "already built in this run")

        def check(out) -> list[str]:
            latest = latest_artifacts(self.db, version.id)
            issues = [f"{t} was not stored" for t in types if t not in latest]
            issues += [f"{t} is empty" for t in types if t in latest and len(latest[t].content.strip()) < 40]
            return issues

        out, state = self.run_step(state, step, lambda rid: run_blueprint(self.db, project.id, rid, types=types, **kwargs), check)
        if out is not None:
            state = {**state, "artifacts": {**state.get("artifacts", {}), **out.get("sections", {})}}
        return state

    def product_design(self, state: ProjectState) -> ProjectState:
        return self._blueprint(state, "product_design", self._only(["ui_ux"]))

    def technical_architect(self, state: ProjectState) -> ProjectState:
        return self._blueprint(state, "technical_architect",
                               self._only(["architecture", "database_schema", "api_spec"]))

    def _only(self, types: list[str]) -> list[str]:
        """An early-design worker builds only its early sections; every other run builds all."""
        early = getattr(self, "_early_types", None)
        return [t for t in types if t in early] if early is not None else types

    def documentation(self, state: ProjectState) -> ProjectState:
        """Documentation Agent: PRD and roadmap (by depth), then the feasibility and business reports."""
        from app.services.blueprint.agent import run_blueprint
        from app.services.export.reports import build_reports

        project, version = self.project_version()
        depth = state.get("depth", "everything")
        types = []
        if depth in ("blueprint", "everything"):
            types = ["prd", "roadmap"] if depth == "everything" else ["prd"]
            if depth == "everything" and "launch_plan" in applicable_types(project.category):
                types.append("launch_plan")  # business: the real-world startup launch plan
        kwargs = {"provider": self.provider} if self.provider else {}
        if (state.get("resume") or state.get("refresh")) and types:
            from app.services.blueprint.agent import latest_artifacts

            have = latest_artifacts(self.db, version.id)
            if state.get("resume"):
                types = [t for t in types if t not in have]
            else:  # refresh: keep only the sections the user edited by hand
                types = [t for t in types if not (t in have and have[t].edited_by_user)]

        def call(rid):
            made: dict[str, int] = {}
            if types:
                made.update(run_blueprint(self.db, project.id, rid, types=types, **kwargs)["sections"])
            if self._reports_after is not None:
                # the reports quote the business model: wait until the business step is done
                self._reports_after.wait(timeout=self.settings.analysis_max_seconds)
                self.db.expire_all()
            p, v = self.project_version()
            made.update(build_reports(self.db, p, v, run_id=rid))
            return {"sections": made}

        def check(out) -> list[str]:
            made = (out or {}).get("sections", {})
            issues = [f"{t} was not stored" for t in types if t not in made]
            if state.get("evaluation_id") and "feasibility_report" not in made:
                issues.append("feasibility report was not stored")
            return issues

        out, state = self.run_step(state, "documentation", call, check)
        if out is not None:
            state = {**state, "artifacts": {**state.get("artifacts", {}), **out["sections"]}}
        return state

    # ------------------------------------------------------------ auto improvement

    def auto_improve(self, state: ProjectState) -> ProjectState:
        """Improvement loop for non-technical projects (no user decisions needed).

        The evaluation's improvement plan (built from the NLP specification and the RAG
        evidence) is applied as a whole, the new version is understood again (the spec is
        rebuilt on top of the improved brief, grounded in the evidence) and re-evaluated
        against the previous evaluation. This repeats while the score rises, up to
        ``auto_improve_rounds``; the best-scoring version becomes current, and the
        blueprint and reports are built from it.
        """
        from app.services.evaluation.improve import run_improvement

        project, _ = self.project_version()
        if state.get("evaluation_reused"):
            return self.skip(state, "improvement", "already improved in an earlier run")
        if state.get("refresh"):
            # an update follows the user's change; self-improvement already ran on this idea
            return self.skip(state, "improvement", "update after your change (no new improvement rounds)")
        if project.expertise != "non_technical":
            return self.skip(state, "improvement", "technical project: you choose which changes to apply")
        if not state.get("evaluation_id"):
            return self.skip(state, "improvement", "no evaluation to improve")

        settings = self.settings
        rounds: list[dict] = []
        best = {"evaluation_id": state["evaluation_id"], "overall_score": state.get("overall_score"),
                "version_id": str(self.parent.version_id)}
        current_eval = state["evaluation_id"]
        tokens_before = self.tokens_used()
        loop_started = time.monotonic()
        stop_reason = f"{settings.auto_improve_rounds} rounds done"
        kwargs = {"provider": self.provider} if self.provider else {}

        for number in range(1, settings.auto_improve_rounds + 1):
            evaluation = self.db.get(Evaluation, uuid.UUID(current_eval))
            score = evaluation.overall_score or 0
            if score >= settings.auto_improve_target_score:
                stop_reason = f"overall score {score} reached the target of {settings.auto_improve_target_score}"
                break
            plan = [i for i in (evaluation.improvements or []) if isinstance(i, dict)]
            if not plan:
                stop_reason = "the evaluation suggested no further changes"
                break
            if self.tokens_used() - tokens_before >= settings.auto_improve_token_budget:
                stop_reason = "improvement token budget reached"
                break
            if time.monotonic() - loop_started >= settings.auto_improve_max_seconds:
                stop_reason = "improvement time budget reached"
                break

            changes = [
                {"title": i.get("title"), "change": i.get("change") or i.get("title"),
                 "dimension": i.get("dimension_affected"), "requirements": i.get("requirements") or [],
                 "evidence_ids": i.get("evidence_ids") or []}
                for i in plan
            ]

            def call(rid, ev=current_eval, ch=changes):
                return run_improvement(self.db, project.id, rid, evaluation_id=ev, changes=ch,
                                       parent_run_id=self.parent.id, **kwargs)

            def check(out) -> list[str]:
                return [] if out and out.get("evaluation_id") else ["no re-evaluation was stored"]

            out, state = self.run_step(state, "improvement", call, check, retries=0)
            if out is None:
                stop_reason = f"round {number} failed"
                break
            # only a round that went through marks the plan as applied by IdeaForm
            # (new dicts, so the JSONB change is detected)
            evaluation = self.db.get(Evaluation, uuid.UUID(current_eval))
            evaluation.improvements = [{**i, "decision": "accepted"} for i in plan]
            self.db.commit()
            # later steps (blueprint, reports) work on the newest version from here on
            parent = self.db.get(AgentRun, self.parent.id)
            parent.version_id = uuid.UUID(out["version_id"])
            self.db.commit()
            self.parent = parent
            gain = (out.get("overall_score") or 0) - score
            rounds.append({"round": number, "version_no": out["version_no"], "from": score,
                           "to": out.get("overall_score"), "changes": len(changes)})
            current_eval = out["evaluation_id"]
            if (out.get("overall_score") or 0) > (best["overall_score"] or 0):
                best = {"evaluation_id": out["evaluation_id"], "overall_score": out.get("overall_score"),
                        "version_id": out["version_id"]}
            if gain < settings.auto_improve_min_gain:
                stop_reason = f"round {number} gained {gain} points, below {settings.auto_improve_min_gain}"
                break

        # the best version wins, even if a later round scored lower
        project, _ = self.project_version()
        if str(project.current_version_id) != best["version_id"]:
            project.current_version_id = uuid.UUID(best["version_id"])
        parent = self.db.get(AgentRun, self.parent.id)
        parent.version_id = uuid.UUID(best["version_id"])
        self.db.commit()
        self.parent = parent

        steps = dict(state.get("steps", {}))
        record = dict(steps.get("improvement") or {"label": STEP_LABELS["improvement"]})
        if not rounds:
            record = {"status": "skipped", "label": STEP_LABELS["improvement"], "reason": stop_reason}
        record.update({"rounds": rounds, "stop_reason": stop_reason,
                       "best_overall_score": best["overall_score"]})
        steps["improvement"] = record
        notices = list(state.get("notices", []))
        if rounds:
            first, last = rounds[0]["from"], best["overall_score"]
            if (last or 0) > (first or 0):
                notices.append(f"IdeaForm improved the idea itself in {len(rounds)} round(s): overall score "
                               f"{first} → {last} ({stop_reason}).")
            else:
                notices.append(f"IdeaForm tried {len(rounds)} improvement round(s) but none scored higher, "
                               f"so it kept the version scoring {first}.")
        return {**state, "steps": steps, "notices": notices, "version_id": best["version_id"],
                "evaluation_id": best["evaluation_id"], "overall_score": best["overall_score"],
                "improvement_rounds": rounds}

    # ------------------------------------------------------------ early design

    def can_build_early(self, project: Project) -> bool:
        """UI/UX and the architecture need the specification, not the scores, so they can be
        written while research runs. A run that keeps its version builds all of them early.
        A non-technical run usually makes a new version in the improvement loop, so it only
        drafts the UI/UX early (with ``analysis_live_preview``): the Blueprint tab is not
        blank meanwhile (the API shows the draft until the new version has its own), and
        the build rewrites it for the improved version."""
        if project.expertise != "non_technical" or self.settings.auto_improve_rounds <= 0:
            return True
        return self.settings.analysis_live_preview

    def early_types(self, project: Project) -> list[str]:
        keeps_version = project.expertise != "non_technical" or self.settings.auto_improve_rounds <= 0
        wanted = ("ui_ux", "architecture", "database_schema", "api_spec") if keeps_version else ("ui_ux",)
        return [t for t in wanted if t in applicable_types(project.category)]

    def start_early_design(self, state: ProjectState) -> ProjectState:
        """Start building the sections that need no evaluation, without waiting for research.

        They run in their own session and thread; every section is saved as soon as it lands,
        so the Blueprint tab fills in side by side with the Research tab.
        """
        from app.schemas.blueprint import applicable_types

        if state.get("stopped") or self._design is not None:
            return state
        allowed = DEPTH_STEPS.get(state.get("depth", "everything"), set(STEPS))
        if "product_design" not in allowed:
            return state
        # SQLite (the tests) shares one connection between threads: keep the run in order there
        if self.db.get_bind().dialect.name == "sqlite":
            return state
        project, _ = self.project_version()
        if not self.can_build_early(project):
            return state
        early = self.early_types(project)
        if not early:
            return state

        self.db.commit()  # everything so far must be visible to the other session
        self._share_live(state)
        self._design_version = self.parent.version_id
        bind = self.db.get_bind()

        def work() -> ProjectState:
            session = Session(bind=bind, autoflush=False, expire_on_commit=False)
            try:
                worker = Orchestrator(session, session.get(AgentRun, self._parent_id), provider=self.provider,
                                      search_provider=self.search_provider, crawler_factory=self.crawler_factory)
                worker.started, worker._live, worker._lock = self.started, self._live, self._lock
                worker._early_types = early
                out = worker.guarded("product_design", worker.product_design)(state)
                if any(t in early for t in ("architecture", "database_schema", "api_spec")):
                    out = worker.guarded("technical_architect", worker.technical_architect)(out)
                # the run as a whole is still working
                row = session.get(Project, self.parent.project_id)
                if row is not None and row.status == "ready":
                    row.status = "analysing"
                    session.commit()
                return out
            except Exception as exc:  # noqa: BLE001 - the final build retries whatever failed
                session.rollback()
                logger.exception("early design failed")
                return {**state, "errors": list(state.get("errors", [])) + [f"Design: {exc}"]}
            finally:
                session.close()

        self._design_pool = self._design_pool or ThreadPoolExecutor(max_workers=3, thread_name_prefix="live")
        self._design = self._design_pool.submit(work)
        return state

    def finish_early_design(self, state: ProjectState) -> ProjectState:
        """Wait for the early design and merge its steps, sections and notices into the run."""
        if self._design is None:
            return state
        future, self._design = self._design, None
        try:
            out = future.result(timeout=self.settings.analysis_max_seconds)
        except Exception as exc:  # noqa: BLE001 - the build below still runs
            logger.exception("early design did not finish")
            return {**state, "errors": list(state.get("errors", [])) + [f"Design: {exc}"]}
        if self._design_version is not None and self._design_version != self.parent.version_id:
            # the improvement loop made a new version: the early sections were drafts of the
            # old one (shown meanwhile), so the build writes them again for the improved idea
            return state
        merged = {**state}
        merged["steps"] = {**state.get("steps", {}), **out.get("steps", {})}
        merged["artifacts"] = {**state.get("artifacts", {}), **out.get("artifacts", {})}
        for key in ("low_confidence", "notices", "errors"):
            merged[key] = list(state.get(key, [])) + [i for i in out.get(key, []) if i not in state.get(key, [])]
        return merged

    def close(self) -> None:
        if self._design_pool is not None:
            self._design_pool.shutdown(wait=True)
            self._design_pool = None

    # ------------------------------------------------------------ live branches

    def _share_live(self, state: ProjectState) -> None:
        """One live view of the run for every thread (created once, then only merged into)."""
        if self._live is None or self._lock is None:
            self._live = {"steps": {}, "low_confidence": [], "notices": [], "errors": []}
            self._lock = threading.Lock()
        with self._lock:
            for name, record in state.get("steps", {}).items():
                self._live["steps"].setdefault(name, record)
            for key in ("low_confidence", "notices", "errors"):
                for item in state.get(key, []):
                    if item not in self._live[key]:
                        self._live[key].append(item)

    def live_enabled(self, state: ProjectState, step: str) -> bool:
        if not self.settings.analysis_live_preview or state.get("stopped"):
            return False
        if step not in DEPTH_STEPS.get(state.get("depth", "everything"), set(STEPS)):
            return False
        # SQLite (the tests) shares one connection between threads: keep the run in order there
        return self.db.get_bind().dialect.name != "sqlite"

    def _spawn(self, state: ProjectState, step: str, node_name: str) -> None:
        """Run ``node_name`` for ``step`` on its own session and thread, sharing the live view."""
        self.db.commit()  # everything so far must be visible to the other session
        self._share_live(state)
        bind = self.db.get_bind()
        parent_id = self.parent.id  # read here: the parent row belongs to this thread's session

        def work() -> ProjectState:
            session = Session(bind=bind, autoflush=False, expire_on_commit=False)
            try:
                worker = Orchestrator(session, session.get(AgentRun, parent_id), provider=self.provider,
                                      search_provider=self.search_provider, crawler_factory=self.crawler_factory)
                worker.started, worker._live, worker._lock = self.started, self._live, self._lock
                return worker.guarded(step, getattr(worker, node_name))(state)
            except Exception as exc:  # noqa: BLE001 - a preview never stops the run
                session.rollback()
                logger.exception("live step %s failed", step)
                return {**state, "errors": list(state.get("errors", [])) + [f"{STEP_LABELS[step]}: {exc}"]}
            finally:
                session.close()

        self._design_pool = self._design_pool or ThreadPoolExecutor(max_workers=3, thread_name_prefix="live")
        self._branches[step] = self._design_pool.submit(work)

    def join_branch(self, state: ProjectState, step: str) -> ProjectState:
        """Wait for a live branch and take its step record (its notices stay its own)."""
        future = self._branches.pop(step, None)
        if future is None:
            return state
        try:
            out = future.result(timeout=self.settings.analysis_max_seconds)
        except Exception as exc:  # noqa: BLE001 - the full step still runs
            logger.exception("live step %s did not finish", step)
            return state
        steps = dict(state.get("steps", {}))
        if step in out.get("steps", {}):
            steps[step] = out["steps"][step]
        return {**state, "steps": steps}

    def start_knowledge_insights(self, state: ProjectState) -> ProjectState:
        """Query expansion -> retrieval -> rerank -> grounded extraction (``nlp.enrichment``)
        over everything research found, side by side with the evaluation."""
        if state.get("stopped") or "knowledge_insights" in self._branches:
            return state
        if "knowledge_insights" not in DEPTH_STEPS.get(state.get("depth", "everything"), set(STEPS)):
            return state
        if self.db.get_bind().dialect.name == "sqlite":
            return state
        self._spawn(state, "knowledge_insights", "knowledge_insights")
        return state

    def knowledge_insights(self, state: ProjectState) -> ProjectState:
        from app.schemas.nlp import EnrichmentOut
        from app.services.nlp.enrichment import enrich

        kwargs = {"provider": self.provider} if self.provider else {}

        def call(rid):
            project, version = self.project_version()
            run = self.db.get(AgentRun, rid)
            run.status, run.started_at = "running", _utcnow()
            self.db.commit()
            result = enrich(self.db, project, version, **kwargs)
            out = EnrichmentOut(**result).model_dump(mode="json")
            run = self.db.get(AgentRun, rid)
            run.model_name = result.get("model")
            usage = result.get("usage") or {}
            run.tokens_in, run.tokens_out = usage.get("tokens_in"), usage.get("tokens_out")
            run.output_ref = out
            self.db.commit()
            return out

        _, state = self.run_step(state, "knowledge_insights", call,
                                 lambda out: [] if isinstance(out, dict) else ["no result"], retries=0)
        return state

    def start_first_sources(self, state: ProjectState) -> ProjectState:
        """Start a small research pass from the idea text while understanding runs."""
        if not self.live_enabled(state, "first_sources") or state.get("resume") or state.get("refresh"):
            return state
        self._spawn(state, "first_sources", "first_sources")
        return state

    def first_sources(self, state: ProjectState) -> ProjectState:
        from app.services.research.agent import run_research

        project, _ = self.project_version()

        def call(rid):
            return run_research(self.db, project.id, rid, provider=self.search_provider,
                                crawler_factory=self.crawler_factory, quick=True)

        _, state = self.run_step(state, "first_sources", call,
                                 lambda out: [] if isinstance(out, dict) else ["no result"], retries=0)
        return state

    def start_preliminary_evaluation(self, state: ProjectState) -> ProjectState:
        """Quick scores (and the reports built from them) while the full research works."""
        if (state.get("stopped") or state.get("resume") or state.get("refresh")
                or not self.live_enabled(state, "preliminary_evaluation")):
            return state
        allowed = DEPTH_STEPS.get(state.get("depth", "everything"), set(STEPS))
        # only worth it when research sits between understanding and the full evaluation
        if "evaluation" not in allowed or "research" not in allowed:
            return state
        self._spawn(state, "preliminary_evaluation", "preliminary_evaluation")
        return state

    def preliminary_evaluation(self, state: ProjectState) -> ProjectState:
        from app.services.evaluation.agent import run_evaluation
        from app.services.export.reports import build_reports

        project, _ = self.project_version()
        kwargs = {"provider": self.provider} if self.provider else {}

        def call(rid):
            out = run_evaluation(self.db, project.id, rid, preliminary=True,
                                 search_provider=self.search_provider, **kwargs)
            p, v = self.project_version()
            out["reports"] = build_reports(self.db, p, v, run_id=rid)  # the Documents tab too
            return out

        _, state = self.run_step(state, "preliminary_evaluation", call,
                                 lambda out: [] if out and out.get("evaluation_id") else ["no evaluation"],
                                 retries=0)
        return state

    # ------------------------------------------------------------ side by side

    def build_side_by_side(self, state: ProjectState) -> ProjectState:
        """Business, UI/UX, architecture and the documents need the evaluation but not each
        other, so they run at the same time. Each works on its own session and saves its
        section as soon as it is ready; the run's progress shows every one of them live."""
        state = self.finish_early_design(state)  # sections already built during research
        state = self.join_branch(state, "knowledge_insights")
        branches = ["business", "product_design", "technical_architect", "documentation"]
        self.db.commit()  # everything so far must be visible to the other sessions
        live = {"steps": dict(state.get("steps", {})), "low_confidence": list(state.get("low_confidence", [])),
                "notices": list(state.get("notices", [])), "errors": list(state.get("errors", []))}
        lock = threading.Lock()
        business_done = threading.Event()
        bind = self.db.get_bind()

        def run(step: str) -> ProjectState:
            session = Session(bind=bind, autoflush=False, expire_on_commit=False)
            try:
                worker = Orchestrator(session, session.get(AgentRun, self._parent_id), provider=self.provider,
                                      search_provider=self.search_provider, crawler_factory=self.crawler_factory)
                worker.started, worker._live, worker._lock = self.started, live, lock
                if step == "documentation":
                    worker._reports_after = business_done
                return worker.guarded(step, getattr(worker, step))(state)
            except Exception as exc:  # noqa: BLE001 - one branch failing must not stop the others
                session.rollback()
                logger.exception("side-by-side step %s failed", step)
                steps = dict(state.get("steps", {}))
                steps[step] = {"status": "failed", "label": STEP_LABELS[step], "error": str(exc)[:500]}
                return {**state, "steps": steps,
                        "errors": list(state.get("errors", [])) + [f"{STEP_LABELS[step]}: {exc}"],
                        "low_confidence": list(state.get("low_confidence", [])) + [step]}
            finally:
                if step == "business":
                    business_done.set()
                session.close()

        with ThreadPoolExecutor(max_workers=len(branches), thread_name_prefix="analysis") as pool:
            results = list(pool.map(run, branches))

        merged: ProjectState = dict(state)
        merged["steps"] = dict(state.get("steps", {}))
        for key in ("low_confidence", "notices", "errors"):
            merged[key] = list(state.get(key, []))
        merged["artifacts"] = dict(state.get("artifacts", {}))
        for step, out in zip(branches, results):
            fresh = out.get("steps", {}).get(step)
            before = merged["steps"].get(step)
            # a step that already ran early in this run keeps its own record (success or failure),
            # instead of turning into "already built in this run"
            if fresh is not None and not (before and before.get("status") in ("succeeded", "failed")
                                         and fresh.get("status") == "skipped"):
                merged["steps"][step] = fresh
            for key in ("low_confidence", "notices", "errors"):
                for item in out.get(key, []):
                    if item not in merged[key]:
                        merged[key].append(item)
            merged["artifacts"].update(out.get("artifacts", {}))
            if step == "business":
                merged["business_model"] = out.get("business_model", False)
            if out.get("stopped") and not merged.get("stopped"):
                merged["stopped"] = out["stopped"]
        self.db.expire_all()
        self._save_progress(merged)
        return merged

    # ------------------------------------------------------------ graph

    def guarded(self, step: str, node: Callable[[ProjectState], ProjectState]):
        """Wrap a node: skip it when the depth excludes it, the run stopped, or a budget ran out."""
        def wrapped(state: ProjectState) -> ProjectState:
            if state.get("stopped"):
                return self.skip(state, step, state["stopped"])
            if step not in DEPTH_STEPS.get(state.get("depth", "everything"), set(STEPS)):
                out = self.skip(state, step, f"not part of the '{state.get('depth')}' help level")
                self._save_progress(out)
                return out
            reason = self.over_budget()
            if reason:
                out = self.skip({**state, "stopped": reason}, step, reason)
                out["notices"] = list(out.get("notices", [])) + [f"Stopped early: {reason}. Finished steps are kept."]
                self._save_progress(out)
                return out
            out = node(state)
            self._save_progress(out)
            return out
        return wrapped

    def after_validation(self, state: ProjectState) -> str:
        if (state.get("evidence_issues") and state.get("evaluation_retries", 0) < MAX_EVALUATION_RETRIES
                and not state.get("stopped")):
            return "retry"
        return "continue"

    def count_retry(self, state: ProjectState) -> ProjectState:
        flagged = list(state.get("low_confidence", []))
        notices = list(state.get("notices", [])) + [
            "Evidence validation found broken references, so the evaluation was run again."
        ]
        return {**state, "evaluation_retries": state.get("evaluation_retries", 0) + 1,
                "low_confidence": flagged, "notices": notices}

    def build(self):
        graph = StateGraph(ProjectState)
        graph.add_node("understand", self.guarded("understanding", self.understand))
        graph.add_node("research", self.guarded("research", self.research))
        graph.add_node("evaluate", self.guarded("evaluation", self.evaluate))
        graph.add_node("validate_evidence", self.guarded("evidence_validation", self.validate_evidence))
        graph.add_node("retry_evaluation", self.count_retry)
        graph.add_node("improve", self.guarded("improvement", self.auto_improve))
        graph.add_node("build", self.build_side_by_side)
        graph.add_edge(START, "understand")
        graph.add_edge("understand", "research")
        graph.add_edge("research", "evaluate")
        graph.add_edge("evaluate", "validate_evidence")
        graph.add_conditional_edges("validate_evidence", self.after_validation,
                                    {"retry": "retry_evaluation", "continue": "improve"})
        graph.add_edge("improve", "build")
        graph.add_edge("retry_evaluation", "evaluate")
        graph.add_edge("build", END)
        return graph.compile()


def run_analysis(
    db: Session,
    project_id: uuid.UUID,
    run_id: uuid.UUID,
    *,
    depth: str | None = None,
    resume: bool = False,
    refresh: bool = False,
    provider=None,
    search_provider=None,
    crawler_factory=None,
) -> dict:
    """Run the whole pipeline for the project's current version under the analysis run ``run_id``.

    ``resume``: finish an earlier analysis instead of redoing it. Research, the evaluation and
    blueprint sections that already exist for this version are reused; only what is missing
    runs. This is what lets IdeaForm complete a project on its own (e.g. after a stopped run).

    ``refresh``: the user changed the specification. Research is reused; the evaluation and the
    blueprint are made again for the new requirements, except sections the user edited by hand.
    """
    parent = db.get(AgentRun, run_id)
    project = db.get(Project, project_id)
    if parent is None or project is None:
        raise ValueError("analysis run or project not found")
    if parent.version_id is None:
        parent.version_id = project.current_version_id
    parent.status, parent.started_at = "running", _utcnow()
    project.status = "analysing"
    db.commit()

    orchestrator = Orchestrator(db, parent, provider=provider, search_provider=search_provider,
                                crawler_factory=crawler_factory)
    state: ProjectState = {
        "project_id": str(project.id),
        "version_id": str(parent.version_id),
        "depth": depth or project.help_level or "everything",
        "steps": {}, "low_confidence": [], "notices": [], "errors": [], "artifacts": {},
        "evaluation_retries": 0, "stopped": None, "resume": resume, "refresh": refresh,
    }
    try:
        final: ProjectState = orchestrator.build().invoke(state, {"recursion_limit": 40})
    except Exception as exc:  # noqa: BLE001 - unexpected graph error: record it, keep finished work
        orchestrator.close()
        logger.exception("analysis failed for %s", project_id)
        db.rollback()
        parent = db.get(AgentRun, run_id)
        parent.status, parent.finished_at = "failed", _utcnow()
        parent.error_message = str(exc)[:2_000]
        project = db.get(Project, project_id)
        project.status = "ready" if project.status == "analysing" else project.status
        db.commit()
        run_events.notify(run_id)
        raise
    finally:
        orchestrator.close()

    tokens_in, tokens_out = db.execute(
        select(func.coalesce(func.sum(AgentRun.tokens_in), 0), func.coalesce(func.sum(AgentRun.tokens_out), 0))
        .where(AgentRun.parent_run_id == run_id)
    ).one()
    models = db.scalars(
        select(AgentRun.model_name).where(AgentRun.parent_run_id == run_id).where(AgentRun.model_name.is_not(None)).distinct()
    ).all()
    understood = final["steps"].get("understanding", {}).get("status") != "failed"
    summary = {
        "steps": ordered_steps(final.get("steps", {})),
        "depth": final.get("depth"),
        "evaluation_id": final.get("evaluation_id"),
        "overall_score": final.get("overall_score"),
        "evidence": final.get("evidence"),
        "improvement_rounds": final.get("improvement_rounds", []),
        "version_id": final.get("version_id"),
        "sources": final.get("sources"),
        "artifacts": final.get("artifacts", {}),
        "low_confidence": sorted(set(final.get("low_confidence", []))),
        "notices": final.get("notices", []),
        "errors": final.get("errors", []),
        "stopped": final.get("stopped"),
        "tokens": int(tokens_in) + int(tokens_out),
        "seconds": round(time.monotonic() - orchestrator.started, 1),
    }
    parent = db.get(AgentRun, run_id)
    parent.status = "succeeded" if understood else "failed"
    parent.finished_at = _utcnow()
    parent.tokens_in, parent.tokens_out = int(tokens_in), int(tokens_out)
    parent.model_name = ", ".join(sorted(models)) or None
    parent.prompt_version = "orchestrator/v1"
    parent.output_ref = summary
    if not understood:
        parent.error_message = "; ".join(final.get("errors", []))[:2_000]
    project = db.get(Project, project_id)
    project.status = "ready" if understood else "failed"
    db.commit()
    run_events.notify(run_id)
    return summary


def artifact_counts(db: Session, version_id: uuid.UUID) -> dict[str, int]:
    rows = db.execute(
        select(ProjectArtifact.artifact_type, func.max(ProjectArtifact.artifact_version))
        .where(ProjectArtifact.version_id == version_id).group_by(ProjectArtifact.artifact_type)
    ).all()
    return {t: v for t, v in rows if t in BLUEPRINT_TYPES or t in ("feasibility_report", "business_model")}
