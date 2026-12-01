"""Improvement loop (AI_DESIGN 5.6): accepted changes -> new idea version -> re-evaluate.

1. The API records accept/reject/edit decisions in ``project_feedback``.
2. Here the strong model rewrites the idea with the accepted (or edited) changes.
3. A new version is created on top of the evaluated one and made current.
4. Understanding runs on it; requirements the user confirmed or edited are carried over.
5. The Evaluation Agent re-runs with the previous evaluation as its baseline, so every
   dimension stores the previous score and a stated reason for the change. Research
   is reused: KB-C belongs to the project, not to a version.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.agent import AgentRun
from app.models.evaluation import Evaluation
from app.models.project import (
    PRIORITIES,
    REQ_TYPES,
    Project,
    ProjectRequirement,
    ProjectVersion,
)
from app.services.evaluation import evaluator
from app.services.evaluation.agent import run_evaluation
from app.services.llm import get_llm
from app.services.nlp.pipeline import (
    _fail_run,
    _start_run,
    _user_text,
    is_non_technical,
    requirement_lines,
    run_understanding,
)

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _sub_run(
    db: Session,
    project: Project,
    version: ProjectVersion,
    name: str,
    parent_run_id: uuid.UUID | None = None,
    **ref,
) -> AgentRun:
    run = AgentRun(
        project_id=project.id,
        version_id=version.id,
        agent_name=name,
        status="queued",
        parent_run_id=parent_run_id,  # inside a full analysis: counted in its budget
        input_ref={"version_id": str(version.id), "triggered_by": "improvement", **ref},
    )
    db.add(run)
    db.commit()
    return run


def _rewrite_context(base: ProjectVersion, evaluation: Evaluation, changes: list[dict]) -> str:
    """NLP + RAG for the rewrite: the current requirements and the evidence the changes cite."""
    lines = requirement_lines(base)
    cited = {ref for c in changes for ref in (c.get("evidence_ids") or [])}
    passages = [
        f"[{e.get('id')}] {e.get('title') or 'source'}: {str(e.get('snippet') or '')[:400]}"
        for e in (evaluation.evidence or [])
        if isinstance(e, dict) and e.get("id") in cited
    ]
    parts = []
    if lines:
        parts.append("CURRENT REQUIREMENTS:\n" + "\n".join(f"- {r}" for r in lines)[:3000])
    if passages:
        parts.append("EVIDENCE BEHIND THE CHANGES:\n" + "\n".join(passages)[:3000])
    return "\n\n".join(parts)


def run_improvement(
    db: Session,
    project_id: uuid.UUID,
    run_id: uuid.UUID | None = None,
    *,
    evaluation_id: str,
    changes: list[dict],
    note: str | None = None,
    provider=None,
    search_provider=None,
    parent_run_id: uuid.UUID | None = None,
) -> dict:
    project = db.get(Project, project_id)
    if project is None:
        raise ValueError(f"Project {project_id} not found")
    run = _start_run(db, run_id)

    try:
        evaluation = db.get(Evaluation, uuid.UUID(str(evaluation_id)))
        base = db.get(ProjectVersion, evaluation.version_id) if evaluation else None
        if base is None or base.project_id != project.id:
            raise ValueError("Evaluation not found for this project")
        provider = provider or get_llm()

        rewritten, rewrite_result = evaluator.rewrite_idea(
            provider,
            title=project.title,
            idea_text=base.idea_text,
            changes=changes,
            note=note,
            context=_rewrite_context(base, evaluation, changes),
        )
        titles = [c.get("title") for c in changes if c.get("title")]
        change_summary = (rewritten.change_summary or "").strip() or (
            "Applied: " + "; ".join(titles) if titles else "Applied the user's change."
        )

        # lock the project row so two concurrent edits cannot pick the same number
        db.execute(select(Project.id).where(Project.id == project.id).with_for_update())
        next_no = (
            db.scalar(
                select(func.max(ProjectVersion.version_no)).where(
                    ProjectVersion.project_id == project.id
                )
            )
            or 0
        ) + 1
        version = ProjectVersion(
            project_id=project.id,
            version_no=next_no,
            idea_text=rewritten.idea_text.strip(),
            change_summary=change_summary[:1000],
            parent_version_id=base.id,
        )
        if is_non_technical(project):
            # the founder's own words stay the anchor of every later version
            version.structured_idea = {"user_text": _user_text(base)}
        db.add(version)
        db.flush()
        non_technical = is_non_technical(project)
        # the user's own rows travel to the next version; for a non-technical user every
        # other row is IdeaForm's and is rewritten by understanding the new version
        carried = [
            (r.req_type, r.description, r.priority, r.confirmed, "research" if r.source == "research" else "user")
            for r in base.requirements
            if r.source == "user" or (r.confirmed and (r.source == "research" or not non_technical))
        ]
        # the end-state requirement rows of every applied change (accepted = confirmed)
        for change in changes:
            for row in change.get("requirements") or []:
                if isinstance(row, dict) and str(row.get("description") or "").strip():
                    carried.append(
                        (
                            row.get("req_type") or "functional",
                            str(row["description"]).strip()[:1000],
                            row.get("priority") or "should",
                            True,
                            "ai_suggestion",
                        )
                    )
        project.current_version_id = version.id
        project.status = "analysing"
        if run is not None:
            run.version_id = version.id
        db.commit()

        understanding = _sub_run(db, project, version, "understanding", parent_run_id)
        run_understanding(db, project.id, understanding.id)
        existing = {
            r.description.strip().lower()
            for r in db.scalars(
                select(ProjectRequirement).where(ProjectRequirement.version_id == version.id)
            )
        }
        for req_type, description, priority, confirmed, source in carried:
            key = description.strip().lower()
            if key in existing:
                continue
            existing.add(key)
            db.add(
                ProjectRequirement(
                    version_id=version.id,
                    req_type=req_type if req_type in REQ_TYPES else "functional",
                    description=description,
                    priority=priority if priority in PRIORITIES else "should",
                    source=source,
                    confirmed=confirmed,
                )
            )
        db.commit()

        evaluation_run = _sub_run(
            db,
            project,
            version,
            "evaluation",
            parent_run_id,
            baseline_evaluation_id=str(evaluation.id),
        )
        result = run_evaluation(
            db,
            project.id,
            evaluation_run.id,
            baseline_evaluation_id=evaluation.id,
            provider=provider,
            search_provider=search_provider,
        )

        output = {
            "version_no": version.version_no,
            "version_id": str(version.id),
            "evaluation_id": result["evaluation_id"],
            "change_summary": change_summary,
            "compare": {"a": base.version_no, "b": version.version_no},
            "changes_applied": len(changes) + (1 if note and note.strip() else 0),
            "overall_score": result.get("overall_score"),
            "previous_overall_score": evaluation.overall_score,
        }
        run = db.get(AgentRun, run_id) if run_id else None
        if run is not None:
            run.status = "succeeded"
            run.finished_at = _utcnow()
            run.model_name = rewrite_result.model
            run.tokens_in = rewrite_result.tokens_in
            run.tokens_out = rewrite_result.tokens_out
            run.output_ref = output
        db.commit()
        return output

    except Exception as exc:
        logger.exception("improvement failed for %s", project_id)
        _fail_run(db, project, run_id, exc, "ready")
        raise
