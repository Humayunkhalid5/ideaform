"""Plan advisor: ask for recommendations, read the latest ones, apply the accepted ones."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.projects import _dispatch, _version_or_409, get_owned_project
from app.db.session import get_db
from app.models.agent import AgentRun
from app.models.project import Project
from app.models.user import User
from app.schemas.advice import AdviceApplyRequest
from app.services.evaluation.advisor import AGENT_NAME, apply_advice, latest_advice
from app.services.llm.base import LLMError
from app.services.quota import ensure_within_quota

router = APIRouter(prefix="/projects/{project_id}", tags=["advisor"])


def _advice_out(db: Session, project: Project, run: AgentRun | None) -> dict:
    if run is None:
        return {"run_id": None, "recommendations": []}
    out = dict(run.output_ref or {})
    current = _version_or_409(db, project)
    return {
        "run_id": str(run.id),
        "created_at": (run.finished_at or run.created_at).isoformat(),
        "is_current": out.get("version_id") == str(current.id),
        "current_version_no": current.version_no,
        **out,
    }


@router.post("/advise", status_code=status.HTTP_202_ACCEPTED)
def advise_project(
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    """Run the plan advisor on the current version (research + evaluation -> recommendations)."""
    version = _version_or_409(db, project)
    ensure_within_quota(db, current_user)
    return _dispatch(db, project, version, AGENT_NAME, "advise_project")


@router.get("/advice")
def read_advice(
    project: Project = Depends(get_owned_project), db: Session = Depends(get_db)
) -> dict:
    """The latest recommendations, with each one's status (open, accepted, edited, dismissed)."""
    return _advice_out(db, project, latest_advice(db, project.id))


@router.post("/advice/{run_id}/apply")
def apply_project_advice(
    run_id: uuid.UUID,
    payload: AdviceApplyRequest,
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    run = db.get(AgentRun, run_id)
    if run is None or run.project_id != project.id or run.agent_name != AGENT_NAME:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Recommendations not found.")
    recs = {r.get("id"): r for r in (run.output_ref or {}).get("recommendations") or []}
    unknown = [d.id for d in payload.decisions if d.id not in recs]
    if unknown:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown recommendation id(s): {', '.join(unknown)}")
    for d in payload.decisions:
        if d.decision == "edited" and not (d.edited_text or "").strip():
            raise HTTPException(422, "An edited recommendation needs edited_text.")
    changes_idea = any(
        recs[d.id].get("kind") == "update_idea" and d.decision != "dismissed" for d in payload.decisions
    )
    if changes_idea:
        ensure_within_quota(db, current_user)

    version = _version_or_409(db, project)
    try:
        result = apply_advice(
            db, project, run, version, {d.id: d.model_dump() for d in payload.decisions}
        )
    except LLMError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Rewriting the idea failed: {exc}") from exc
    db.refresh(project)
    return {**result, "advice": _advice_out(db, project, db.get(AgentRun, run.id))}
