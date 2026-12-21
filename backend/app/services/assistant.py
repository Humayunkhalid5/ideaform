"""Project assistant: short answers about one user's own project.

The answer is built from what IdeaForm already stored for the project: the understanding
(NLP: structured idea, requirements), the research knowledge base (RAG: sources and the
passages that match the question), the evaluation, the blueprint sections and the state of
the analysis run. The model is told to summarise, never to dump the data: what is done,
what is still running, and roughly how long the rest takes. The time estimate is computed
here from real run durations, so the model only words it.

Groq answers first (``ASSISTANT_PROVIDER`` can put Gemini first); when the first provider
fails or is not configured, the other one is tried.
"""

from __future__ import annotations

import json
import logging
import statistics
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.agent import AgentRun
from app.models.project import Project, ProjectRequirement, ProjectVersion
from app.models.research import ResearchChunk, ResearchSource
from app.services.llm.base import ChatMessage, LLMError, LLMNotConfigured, LLMProvider, LLMTier

logger = logging.getLogger(__name__)

# typical full-analysis seconds per help level when this install has no finished runs yet
DEFAULT_RUN_SECONDS = {"evaluate": 120, "research": 240, "blueprint": 300, "everything": 300}
MAX_ANSWER_TOKENS = 450
MAX_HISTORY = 6

SYSTEM_PROMPT = """You are IdeaForm's project assistant. You answer the owner's questions about \
their own project, using only the PROJECT DATA given to you.

Rules:
- Plain text only: no headings, no bold or other Markdown except "- " bullets.
- Summarise. Two to five short sentences or up to four short bullets. Never paste lists, \
tables, raw JSON or long quotes from the data.
- When asked about progress, say what is done, what is running now, and the approximate time \
left exactly as given in "estimate" (say "about" and round it, e.g. "about 3 minutes"). If the \
analysis is finished, say everything is ready (no time needed) and point to the tab where the result is (Overview, \
Understanding, Research, Evaluation, Blueprint, Documents). Never list every step: name the one \
running now and give counts ("4 of 12 steps done").
- Plain words for a non-technical owner unless expertise is "technical".
- If the data does not contain the answer, say what is not known yet and when it will be \
(for example after research finishes). Never invent scores, sources, names or numbers.
- Only talk about this project and IdeaForm. Politely decline anything else.
- Scores are estimates, not guarantees; say so if you mention a score."""


# --------------------------------------------------------------------------- rate limit

_ASKS: dict[str, deque] = defaultdict(deque)
_ASKS_LOCK = threading.Lock()


def allow_question(user_id: str, now: float | None = None) -> bool:
    """A sliding one-hour window per user, kept in memory (the answers are cheap and short)."""
    limit = get_settings().assistant_max_questions_per_hour
    if limit <= 0:
        return True
    now = now or time.monotonic()
    with _ASKS_LOCK:
        asks = _ASKS[user_id]
        while asks and now - asks[0] > 3600:
            asks.popleft()
        if len(asks) >= limit:
            return False
        asks.append(now)
        return True


# --------------------------------------------------------------------------- progress


@dataclass
class Progress:
    state: str  # not_started | running | finished | stopped | failed
    steps_done: list[str] = field(default_factory=list)
    steps_running: list[str] = field(default_factory=list)
    steps_failed: list[str] = field(default_factory=list)
    steps_left: list[str] = field(default_factory=list)
    elapsed_seconds: int | None = None
    remaining_seconds: int | None = None
    total_seconds: int | None = None
    stopped_reason: str | None = None

    def as_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v not in (None, [])}


def _seconds(run: AgentRun) -> float | None:
    if run.started_at and run.finished_at:
        return (run.finished_at - run.started_at).total_seconds()
    return None


def typical_run_seconds(db: Session, help_level: str) -> int:
    """Median length of the last finished analyses at this depth, else a sensible default."""
    rows = db.execute(
        select(AgentRun.started_at, AgentRun.finished_at)
        .join(Project, Project.id == AgentRun.project_id)
        .where(AgentRun.agent_name == "analysis", AgentRun.status == "succeeded",
               AgentRun.started_at.is_not(None), AgentRun.finished_at.is_not(None),
               Project.help_level == help_level)
        .order_by(AgentRun.finished_at.desc())
        .limit(15)
    ).all()
    durations = [(f - s).total_seconds() for s, f in rows if f > s]
    durations = [d for d in durations if 20 <= d <= 3 * 3600]  # ignore aborted or stuck ones
    if len(durations) >= 2:
        return int(statistics.median(durations))
    return DEFAULT_RUN_SECONDS.get(help_level, 300)


def analysis_progress(db: Session, project: Project) -> Progress:
    from app.services.orchestrator.graph import DEPTH_STEPS, STEP_LABELS, STEPS

    wanted = [s for s in STEPS if s in DEPTH_STEPS.get(project.help_level, set(STEPS))]
    run = db.scalars(
        select(AgentRun).where(AgentRun.project_id == project.id, AgentRun.agent_name == "analysis")
        .order_by(AgentRun.started_at.desc().nulls_first()).limit(1)
    ).first()
    typical = typical_run_seconds(db, project.help_level)
    if run is None:
        return Progress(state="not_started", steps_left=[STEP_LABELS[s] for s in wanted],
                        remaining_seconds=typical, total_seconds=typical)

    output = run.output_ref if isinstance(run.output_ref, dict) else {}
    records = output.get("steps") or []
    if isinstance(records, dict):
        records = [{"step": k, **v} for k, v in records.items()]
    by_step = {r.get("step"): r for r in records if isinstance(r, dict)}
    progress = Progress(state="running")
    for step in wanted:
        status = (by_step.get(step) or {}).get("status")
        label = STEP_LABELS[step]
        if status in ("succeeded", "skipped"):
            progress.steps_done.append(label)
        elif status == "running":
            progress.steps_running.append(label)
        elif status == "failed":
            progress.steps_failed.append(label)
        else:
            progress.steps_left.append(label)

    now = datetime.now(timezone.utc)
    if run.status in ("queued", "running", "retrying"):
        started = run.started_at or now
        elapsed = max(0, int((now - started).total_seconds()))
        # time-based share and step-based share; the larger "left" of the two is the honest one
        by_time = max(typical - elapsed, 0)
        share_left = (len(progress.steps_left) + 0.5 * len(progress.steps_running)) / max(len(wanted), 1)
        by_steps = int(typical * share_left)
        remaining = max(by_time, by_steps, 20 if (progress.steps_left or progress.steps_running) else 0)
        progress.elapsed_seconds, progress.remaining_seconds = elapsed, remaining
        progress.total_seconds = elapsed + remaining
        return progress

    progress.elapsed_seconds = int(_seconds(run) or 0) or None
    stopped = output.get("stopped")
    if stopped:
        progress.state, progress.stopped_reason = "stopped", str(stopped)[:200]
    elif run.status == "failed":
        progress.state = "failed"
    else:
        progress.state = "finished"
    if progress.state != "finished" and (progress.steps_left or progress.steps_failed):
        share = (len(progress.steps_left) + len(progress.steps_failed)) / max(len(wanted), 1)
        progress.remaining_seconds = max(20, int(typical * share))  # if the analysis is run again
    return progress


def humanize_seconds(seconds: int | None) -> str | None:
    if seconds is None:
        return None
    if seconds < 60:
        return "under a minute"
    minutes = round(seconds / 60)
    if minutes < 60:
        return f"about {minutes} minute{'s' if minutes != 1 else ''}"
    hours, rest = divmod(minutes, 60)
    return f"about {hours} h {rest} min" if rest else f"about {hours} h"


# --------------------------------------------------------------------------- context


def _version(db: Session, project: Project) -> ProjectVersion | None:
    from app.api.projects import current_version

    return current_version(db, project)


def _clip(text: str | None, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _passages(db: Session, project: Project, question: str) -> list[dict]:
    """RAG: the few stored passages closest to the question, from this project's knowledge."""
    from app.services.knowledge.retrieval import Scope, search

    scope = Scope(user_id=project.user_id, project_id=project.id)
    try:
        found = search(db, question, scope=scope, rerank=False, k=4)
    except Exception as exc:  # noqa: BLE001 - embeddings may be unavailable; keywords still work
        logger.info("assistant vector search unavailable (%s), using keywords", type(exc).__name__)
        db.rollback()
        try:
            found = search(db, question, scope=scope, mode="keyword", rerank=False, k=4)
        except Exception:  # noqa: BLE001
            db.rollback()
            return []
    return [{"source": _clip(p.title or p.publisher or p.url, 80), "excerpt": _clip(p.content, 320)}
            for p in found]


def build_context(db: Session, project: Project, question: str) -> tuple[dict, Progress]:
    from app.services.blueprint.agent import latest_artifacts
    from app.services.evaluation.agent import latest_evaluation

    version = _version(db, project)
    progress = analysis_progress(db, project)
    context: dict = {
        "project": {
            "title": project.title, "category": project.category, "status": project.status,
            "expertise": project.expertise, "depth": project.help_level,
            "location": project.location,
        },
        "analysis": {**progress.as_dict(), "estimate": humanize_seconds(progress.remaining_seconds)},
    }
    if version is None:
        return context, progress

    idea = version.structured_idea if isinstance(version.structured_idea, dict) else {}
    context["understanding"] = {
        "version": version.version_no,
        "idea": _clip(version.idea_text, 500),
        "problem": _clip(idea.get("problem"), 300) or None,
        "target_users": (idea.get("target_users") or [])[:5],
        "key_features": (idea.get("key_features") or [])[:6],
        "missing_information": (idea.get("missing_information") or [])[:4],
    }
    requirements = db.scalars(
        select(ProjectRequirement).where(ProjectRequirement.version_id == version.id)
    ).all()
    if requirements:
        by_type: dict[str, int] = defaultdict(int)
        for r in requirements:
            by_type[r.req_type] += 1
        context["requirements"] = {
            "count": len(requirements), "by_type": dict(by_type),
            "must_have": [_clip(r.description, 120) for r in requirements if r.priority == "must"][:5],
        }

    sources = db.scalar(select(func.count()).select_from(ResearchSource)
                        .where(ResearchSource.project_id == project.id)) or 0
    if sources:
        verified = db.scalar(select(func.count()).select_from(ResearchSource)
                             .where(ResearchSource.project_id == project.id, ResearchSource.verified)) or 0
        chunks = db.scalar(select(func.count()).select_from(ResearchChunk)
                           .where(ResearchChunk.project_id == project.id)) or 0
        titles = db.scalars(select(ResearchSource.title).where(ResearchSource.project_id == project.id)
                            .order_by(ResearchSource.created_at.desc()).limit(4)).all()
        context["research"] = {"sources": int(sources), "verified_sources": int(verified),
                               "passages_indexed": int(chunks),
                               "recent_sources": [_clip(t, 80) for t in titles if t]}
    passages = _passages(db, project, question)
    if passages:
        context["relevant_passages"] = passages

    evaluation = latest_evaluation(db, version.id)
    if evaluation is not None:
        dims = sorted(evaluation.dimensions, key=lambda d: d.score) if hasattr(evaluation, "dimensions") else []
        context["evaluation"] = {
            "overall_score": evaluation.overall_score,
            "preliminary": bool(evaluation.prompt_version and evaluation.prompt_version.endswith("preliminary")),
            "summary": _clip(evaluation.summary, 400),
            "weakest": [f"{d.dimension} {d.score}" for d in dims[:2]],
            "strongest": [f"{d.dimension} {d.score}" for d in dims[-2:]][::-1],
            "top_risks": [_clip(r.get("title") if isinstance(r, dict) else str(r), 120)
                          for r in (evaluation.risks or [])[:3] if r],
        }
    artifacts = latest_artifacts(db, version.id)
    if artifacts:
        context["blueprint_ready"] = sorted(artifacts)
    return context, progress


# --------------------------------------------------------------------------- answering


def _providers() -> list[LLMProvider]:
    from app.services.llm import get_llm
    from app.services.llm.gemini import GeminiProvider

    settings = get_settings()
    groq: LLMProvider = get_llm()
    gemini = GeminiProvider(settings)
    order = [gemini, groq] if settings.assistant_provider.lower() == "gemini" else [groq, gemini]
    return [p for p in order if not isinstance(p, GeminiProvider) or p.configured]


@dataclass
class Answer:
    text: str
    provider: str
    model: str
    tokens: int


def answer(context: dict, question: str, history: list[dict] | None = None) -> Answer:
    data = json.dumps(context, ensure_ascii=False, default=str)
    messages = [ChatMessage.system(SYSTEM_PROMPT), ChatMessage.system(f"PROJECT DATA:\n{data}")]
    for turn in (history or [])[-MAX_HISTORY:]:
        role, content = turn.get("role"), _clip(turn.get("content"), 600)
        if role in ("user", "assistant") and content:
            messages.append(ChatMessage(role=role, content=content))
    messages.append(ChatMessage.user(_clip(question, 800)))

    errors: list[str] = []
    for provider in _providers():
        try:
            result = provider.complete(messages, tier=LLMTier.FAST, max_tokens=MAX_ANSWER_TOKENS,
                                       temperature=0.2, reasoning_effort="low")
        except LLMNotConfigured as exc:
            errors.append(f"{provider.name}: {exc}")
            continue
        except LLMError as exc:
            logger.warning("assistant: %s failed: %s", provider.name, str(exc)[:200])
            errors.append(f"{provider.name}: {str(exc)[:160]}")
            continue
        return Answer(text=result.text.strip(), provider=provider.name, model=result.model,
                      tokens=result.tokens_in + result.tokens_out)
    raise LLMError("; ".join(errors) or "No AI provider is configured.")
