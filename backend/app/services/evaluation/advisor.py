"""Plan advisor: evidence-backed recommendations to improve the plan, and applying them.

``run_advice`` reads the research evidence (KB-C plus the KB-A business benchmarks and
KB-B), the latest evaluation and the current requirements, and asks the strong model for
concrete recommendations: add, rewrite or remove a requirement, or change the idea. They
are validated (targets must exist, unknown evidence ids are dropped) and stored on the
advisor's ``agent_runs.output_ref`` together with the evidence they cite.

``apply_advice`` applies the ones the user accepted or edited. Requirement changes go
straight onto the current version. Idea changes are written into a new version (with the
requirements carried over), which is understood again; the user then re-runs research,
evaluation or the blueprint from the UI.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.agent import AgentRun
from app.models.evaluation import Evaluation
from app.models.project import Project, ProjectRequirement, ProjectVersion
from app.schemas.advice import AdviceResult
from app.schemas.evaluation import DIMENSION_LABELS
from app.services.evaluation import evaluator, prompts
from app.services.evaluation.agent import _understand_first, latest_evaluation
from app.services.evaluation.evidence import EvidenceSet, filter_ids, format_block, gather_evidence
from app.services.llm import ChatMessage, generate_json, get_llm
from app.services.llm.base import LLMTier
from app.services.nlp import clarity
from app.services.nlp.pipeline import _fail_run, _load, _start_run, run_understanding

logger = logging.getLogger(__name__)

AGENT_NAME = "advisor"
EVIDENCE_CHARS = 320


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def requirements_of(db: Session, version_id: uuid.UUID) -> list[ProjectRequirement]:
    return list(
        db.scalars(
            select(ProjectRequirement)
            .where(ProjectRequirement.version_id == version_id)
            .order_by(ProjectRequirement.created_at, ProjectRequirement.id)
        ).all()
    )


def latest_advice(db: Session, project_id: uuid.UUID) -> AgentRun | None:
    return db.scalar(
        select(AgentRun)
        .where(AgentRun.project_id == project_id)
        .where(AgentRun.agent_name == AGENT_NAME)
        .where(AgentRun.status == "succeeded")
        .order_by(AgentRun.finished_at.desc().nulls_last(), AgentRun.id)
        .limit(1)
    )


def _evaluation_block(evaluation: Evaluation | None) -> str:
    if evaluation is None:
        return "EVALUATION: none yet (base the advice on the evidence and requirements)."
    dims = sorted(evaluation.dimensions, key=lambda d: d.score)
    lines = [
        f"- {d.dimension} ({DIMENSION_LABELS.get(d.dimension, d.dimension)}): {d.score} "
        f"({d.confidence}) - {(d.explanation or '')[:180]}"
        for d in dims
    ]
    risks = [
        f"- {r.get('title')} ({r.get('severity')})" for r in (evaluation.risks or [])[:5] if isinstance(r, dict)
    ]
    already = [
        f"- {i.get('title')}" for i in (evaluation.improvements or [])[:5] if isinstance(i, dict)
    ]
    return (
        f"EVALUATION (overall {evaluation.overall_score}; weakest first):\n" + "\n".join(lines)
        + ("\nTOP RISKS:\n" + "\n".join(risks) if risks else "")
        + ("\nIDEA CHANGES THE EVALUATION ALREADY SUGGESTED (do not repeat them):\n" + "\n".join(already) if already else "")
    )


def _validate(
    parsed: AdviceResult, numbered: dict[str, ProjectRequirement], evidence: EvidenceSet
) -> tuple[list[dict], list[str]]:
    valid = set(evidence.by_id)
    out: list[dict] = []
    notes: list[str] = []
    seen: set[str] = set()
    for rec in parsed.recommendations:
        text = (rec.text or "").strip()
        target = numbered.get(rec.target or "")
        if rec.kind in ("update_requirement", "remove_requirement") and target is None:
            notes.append(f"Skipped \"{rec.title}\": it names a requirement that does not exist.")
            continue
        if rec.kind in ("add_requirement", "update_requirement", "update_idea") and len(text) < 3:
            notes.append(f"Skipped \"{rec.title}\": no concrete change was given.")
            continue
        key = f"{rec.kind}:{(text or rec.target or rec.title).lower()}"
        if key in seen:
            continue
        seen.add(key)
        if rec.kind == "add_requirement" and text.lower() in {
            r.description.strip().lower() for r in numbered.values()
        }:
            continue
        ids, _ = filter_ids(rec.evidence_ids, valid)
        out.append(
            {
                "id": str(uuid.uuid4()),
                "kind": rec.kind,
                "title": rec.title.strip(),
                "rationale": rec.rationale.strip(),
                "text": text,
                "req_type": rec.req_type or (target.req_type if target else "functional"),
                "priority": clarity.calibrate_priority(rec.priority or "should", "ai_suggestion"),
                "target_requirement_id": str(target.id) if target else None,
                "target_text": target.description if target else None,
                "expected_effect": rec.expected_effect.strip(),
                "dimension_affected": rec.dimension_affected,
                "dimension_label": DIMENSION_LABELS.get(rec.dimension_affected or "", ""),
                "evidence_ids": ids,
                "status": "open",
            }
        )
    return out, notes


def run_advice(
    db: Session,
    project_id: uuid.UUID,
    run_id: uuid.UUID | None = None,
    *,
    provider=None,
) -> dict:
    project, version = _load(db, project_id)
    run = _start_run(db, run_id)
    try:
        if version.structured_idea is None:
            _understand_first(db, project, version)
            project, version = _load(db, project_id)
            run = db.get(AgentRun, run_id) if run_id else None

        evaluation = latest_evaluation(db, version.id, final_only=True)
        if evaluation is None and version.parent_version_id:
            evaluation = latest_evaluation(db, version.parent_version_id, final_only=True)

        evidence = gather_evidence(
            db,
            title=project.title,
            structured=version.structured_idea,
            idea_text=version.idea_text,
            user_id=project.user_id,
            project_id=project.id,
        )
        rows = requirements_of(db, version.id)
        numbered = {f"R{i}": r for i, r in enumerate(rows, start=1)}
        req_block = "\n".join(
            f"{key} [{r.req_type}, {r.priority or 'unset'}] {r.description}" for key, r in numbered.items()
        ) or "(no requirements yet)"

        parsed, result = generate_json(
            provider or get_llm(),
            [
                ChatMessage.system(prompts.ADVISOR_TASK),
                ChatMessage.user(
                    f"{evaluator.idea_block(project.title, version.structured_idea, version.idea_text)}"
                    f"\n\nREQUIREMENTS:\n{req_block}\n\n{_evaluation_block(evaluation)}"
                    f"\n\nEVIDENCE:\n{format_block(evidence.items, max_chars=EVIDENCE_CHARS)}"
                ),
            ],
            AdviceResult,
            tier=LLMTier.STRONG,
            temperature=0.3,
            max_tokens=3200,
            reasoning_effort=evaluator.REASONING,
        )
        recommendations, notes = _validate(parsed, numbered, evidence)
        cited = {ref for rec in recommendations for ref in rec["evidence_ids"]}
        output = {
            "summary": parsed.summary.strip(),
            "version_id": str(version.id),
            "version_no": version.version_no,
            "evaluation_id": str(evaluation.id) if evaluation else None,
            "recommendations": recommendations,
            "evidence": [item.as_ref() for item in evidence.items if item.id in cited],
            "evidence_total": len(evidence.items),
            "business_evidence": sum(1 for item in evidence.items if item.kb == "A"),
            "notes": notes,
        }
        project.status = "ready"
        if run is not None:
            run.status = "succeeded"
            run.finished_at = _utcnow()
            run.model_name = result.model
            run.prompt_version = prompts.ADVISOR_PROMPT_VERSION
            run.tokens_in = result.tokens_in
            run.tokens_out = result.tokens_out
            run.output_ref = output
        db.commit()
        return {"recommendations": len(recommendations), "evidence": len(evidence.items)}
    except Exception as exc:
        logger.exception("advisor failed for %s", project_id)
        _fail_run(db, project, run_id, exc, "ready" if version.structured_idea else "failed")
        raise


def _next_version(
    db: Session, project: Project, base: ProjectVersion, idea_text: str, summary: str
) -> ProjectVersion:
    db.execute(select(Project.id).where(Project.id == project.id).with_for_update())
    next_no = (
        db.scalar(select(func.max(ProjectVersion.version_no)).where(ProjectVersion.project_id == project.id))
        or 0
    ) + 1
    version = ProjectVersion(
        project_id=project.id,
        version_no=next_no,
        idea_text=idea_text,
        change_summary=summary[:1000],
        parent_version_id=base.id,
    )
    db.add(version)
    db.flush()
    for row in requirements_of(db, base.id):
        db.add(
            ProjectRequirement(
                version_id=version.id,
                req_type=row.req_type,
                description=row.description,
                priority=row.priority,
                source=row.source,
                confirmed=row.confirmed,
            )
        )
    project.current_version_id = version.id
    return version


def apply_advice(
    db: Session,
    project: Project,
    run: AgentRun,
    version: ProjectVersion,
    decisions: dict[str, dict],
    *,
    provider=None,
) -> dict:
    """Apply accepted/edited recommendations; record every decision on the advisor run."""
    output = dict(run.output_ref or {})
    recs = [dict(r) for r in output.get("recommendations") or []]
    current = {str(r.id): r for r in requirements_of(db, version.id)}
    taken = {r.description.strip().lower() for r in current.values()}
    added = updated = removed = 0
    skipped: list[str] = []
    idea_changes: list[dict] = []

    for rec in recs:
        d = decisions.get(rec["id"])
        if d is None or rec.get("status") not in (None, "open"):
            continue
        rec["status"] = d["decision"]
        if d["decision"] == "dismissed":
            continue
        text = ((d.get("edited_text") or "").strip() if d["decision"] == "edited" else "") or rec.get("text", "")
        if d["decision"] == "edited":
            rec["edited_text"] = text
        kind = rec["kind"]
        if kind == "add_requirement":
            if text.strip().lower() in taken:
                continue
            db.add(
                ProjectRequirement(
                    version_id=version.id,
                    req_type=rec.get("req_type") or "functional",
                    description=text.strip(),
                    priority=rec.get("priority") or "should",
                    source="user",  # the user accepted it, so regeneration keeps it
                    confirmed=True,
                )
            )
            taken.add(text.strip().lower())
            added += 1
        elif kind in ("update_requirement", "remove_requirement"):
            row = current.get(rec.get("target_requirement_id") or "")
            if row is None:
                rec["status"] = "skipped"
                skipped.append(f"\"{rec['title']}\": the requirement is no longer in this version.")
                continue
            if kind == "remove_requirement":
                db.delete(row)
                current.pop(str(row.id), None)
                removed += 1
            else:
                row.description = text.strip()
                row.source = "user"
                row.confirmed = True
                updated += 1
        elif kind == "update_idea":
            idea_changes.append({"title": rec["title"], "change": text})

    new_version = None
    if idea_changes:
        db.flush()
        provider = provider or get_llm()
        rewritten, result = evaluator.rewrite_idea(
            provider, title=project.title, idea_text=version.idea_text, changes=idea_changes, note=None
        )
        summary = (rewritten.change_summary or "").strip() or (
            "Plan advisor: " + "; ".join(c["title"] for c in idea_changes)
        )
        new_version = _next_version(db, project, version, rewritten.idea_text.strip(), summary)
        db.add(
            AgentRun(
                project_id=project.id,
                version_id=new_version.id,
                agent_name=AGENT_NAME,
                status="succeeded",
                input_ref={"advice_run_id": str(run.id), "task": "rewrite_idea"},
                output_ref={"version_no": new_version.version_no, "changes": len(idea_changes)},
                model_name=result.model,
                tokens_in=result.tokens_in,
                tokens_out=result.tokens_out,
                started_at=_utcnow(),
                finished_at=_utcnow(),
            )
        )
        output["applied_version_no"] = new_version.version_no

    output["recommendations"] = recs
    run.output_ref = output  # reassign so the JSONB change is saved
    db.commit()

    if new_version is not None:
        sub = AgentRun(
            project_id=project.id,
            version_id=new_version.id,
            agent_name="understanding",
            status="queued",
            input_ref={"version_id": str(new_version.id), "triggered_by": "advisor"},
        )
        db.add(sub)
        db.commit()
        try:
            run_understanding(db, project.id, sub.id)
        except Exception as exc:  # noqa: BLE001 - the version exists; the user can re-run it
            logger.warning("understanding after advice failed for %s: %s", project.id, exc)
            skipped.append("The new version was saved but could not be understood yet; re-run extraction.")

    return {
        "added": added,
        "updated": updated,
        "removed": removed,
        "idea_changes": len(idea_changes),
        "new_version_no": new_version.version_no if new_version else None,
        "skipped": skipped,
    }
