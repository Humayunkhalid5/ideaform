"""Projects (metadata; content only with a recorded reason), analysis runs and scrape jobs."""

from __future__ import annotations

import logging
import threading
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.admin.core.deps import AdminContext, Page, audit_admin, paginate, require, require_reauth
from app.admin.schemas import ReasonIn
from app.config import get_settings
from app.db.session import SessionLocal, get_db
from app.models.agent import AgentRun, ProjectArtifact
from app.models.evaluation import Evaluation
from app.models.project import Project, ProjectRequirement, ProjectVersion
from app.models.research import ResearchSource
from app.models.scrape import ScrapeJob
from app.models.user import User
from app.services.audit import snapshot

logger = logging.getLogger(__name__)
router = APIRouter(tags=["admin projects"])

PROJECT_FIELDS = ("id", "title", "category", "help_level", "status", "expertise", "location", "created_at", "updated_at")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _get_project(db: Session, project_id: uuid.UUID) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found.")
    return project


@router.get("/projects")
def list_projects(page: Page = Depends(), q: str | None = None, status_: str | None = Query(None, alias="status"),
                  user_id: uuid.UUID | None = None, db: Session = Depends(get_db),
                  ctx: AdminContext = Depends(require("projects.read"))) -> dict:
    query = (select(Project, User.email).join(User, User.id == Project.user_id)
             .order_by(Project.updated_at.desc()))
    if q:
        like = f"%{q.strip().lower()}%"
        query = query.where(func.lower(Project.title).like(like) | func.lower(User.email).like(like))
    if status_:
        query = query.where(Project.status == status_)
    if user_id:
        query = query.where(Project.user_id == user_id)
    return paginate(db, query, page, lambda row: {**snapshot(row[0], PROJECT_FIELDS),
                                                  "user_id": str(row[0].user_id), "user_email": row[1]})


@router.get("/projects/{project_id}")
def project_detail(project_id: uuid.UUID, db: Session = Depends(get_db),
                   ctx: AdminContext = Depends(require("projects.read"))) -> dict:
    project = _get_project(db, project_id)
    owner = db.get(User, project.user_id)
    versions = db.scalar(select(func.count()).select_from(ProjectVersion).where(ProjectVersion.project_id == project.id))
    sources = db.scalar(select(func.count()).select_from(ResearchSource).where(ResearchSource.project_id == project.id))
    runs = db.scalars(select(AgentRun).where(AgentRun.project_id == project.id, AgentRun.parent_run_id.is_(None))
                      .order_by(AgentRun.started_at.desc().nulls_last()).limit(10))
    return {
        **snapshot(project, PROJECT_FIELDS),
        "user": {"id": str(owner.id), "email": owner.email} if owner else None,
        "versions": int(versions or 0), "sources": int(sources or 0),
        "runs": [run_row(r) for r in runs],
    }


@router.get("/projects/{project_id}/content")
def project_content(project_id: uuid.UUID, request: Request, reason: str = Query(min_length=3, max_length=500),
                    db: Session = Depends(get_db), ctx: AdminContext = Depends(require("projects.read_content"))) -> dict:
    """The user's idea, requirements and latest evaluation. Every read is audited with its reason."""
    project = _get_project(db, project_id)
    version = db.get(ProjectVersion, project.current_version_id) if project.current_version_id else None
    requirements = list(db.scalars(select(ProjectRequirement).where(ProjectRequirement.version_id == version.id))) if version else []
    evaluation = db.scalar(select(Evaluation).where(Evaluation.version_id == version.id)
                           .order_by(Evaluation.created_at.desc()).limit(1)) if version else None
    artifacts = list(db.scalars(select(ProjectArtifact.artifact_type, ).where(ProjectArtifact.version_id == version.id)
                                .distinct())) if version else []
    audit_admin(db, request, ctx, "project.content_viewed", "project", project.id, reason=reason)
    db.commit()
    return {
        "project": snapshot(project, PROJECT_FIELDS),
        "version": snapshot(version, ("id", "version_no", "idea_text", "structured_idea", "change_summary", "created_at")) if version else None,
        "requirements": [snapshot(r, ("req_type", "description", "priority", "source", "confirmed")) for r in requirements],
        "evaluation": snapshot(evaluation, ("id", "overall_score", "summary", "risks", "created_at")) if evaluation else None,
        "artifacts": sorted(artifacts),
    }


@router.post("/projects/{project_id}/archive")
def archive_project(project_id: uuid.UUID, payload: ReasonIn, request: Request, db: Session = Depends(get_db),
                    ctx: AdminContext = Depends(require("users.write"))) -> dict:
    project = _get_project(db, project_id)
    before = snapshot(project, PROJECT_FIELDS)
    project.status = "archived"
    audit_admin(db, request, ctx, "project.archived", "project", project.id, before=before,
                after=snapshot(project, PROJECT_FIELDS), reason=payload.reason)
    db.commit()
    return snapshot(project, PROJECT_FIELDS)


@router.delete("/projects/{project_id}")
def delete_project(project_id: uuid.UUID, payload: ReasonIn, request: Request, db: Session = Depends(get_db),
                   ctx: AdminContext = Depends(require("users.delete"))) -> dict:
    require_reauth(ctx)
    project = _get_project(db, project_id)
    before = {**snapshot(project, PROJECT_FIELDS), "user_id": str(project.user_id)}
    db.delete(project)
    audit_admin(db, request, ctx, "project.deleted", "project", project_id, before=before, reason=payload.reason)
    db.commit()
    return {"ok": True}


# ------------------------------------------------------------------ runs


def run_row(run: AgentRun, email: str | None = None, title: str | None = None) -> dict:
    duration = None
    if run.started_at and run.finished_at:
        duration = round((run.finished_at - run.started_at).total_seconds(), 1)
    return {
        "id": str(run.id), "project_id": str(run.project_id), "agent_name": run.agent_name, "status": run.status,
        "tokens": int((run.tokens_in or 0) + (run.tokens_out or 0)), "model_name": run.model_name,
        "error_message": run.error_message, "duration_seconds": duration,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        **({"user_email": email} if email is not None else {}),
        **({"project_title": title} if title is not None else {}),
    }


@router.get("/runs")
def list_runs(page: Page = Depends(), status_: str | None = Query(None, alias="status"), agent: str | None = None,
              db: Session = Depends(get_db), ctx: AdminContext = Depends(require("projects.read"))) -> dict:
    query = (select(AgentRun, User.email, Project.title)
             .join(Project, Project.id == AgentRun.project_id).join(User, User.id == Project.user_id)
             .where(AgentRun.parent_run_id.is_(None))
             .order_by(AgentRun.started_at.desc().nulls_first()))
    if status_:
        query = query.where(AgentRun.status == status_)
    if agent:
        query = query.where(AgentRun.agent_name == agent)
    return paginate(db, query, page, lambda row: run_row(row[0], row[1], row[2]))


def _start_analysis(project_id: uuid.UUID, run_id: uuid.UUID, depth: str | None) -> None:
    """Hand the retried analysis to Celery, or run it in this process (JOBS_INLINE)."""
    if not get_settings().jobs_inline:
        try:
            from app.worker import tasks

            tasks.analyse_project.delay(str(project_id), str(run_id), depth, True, False)
            return
        except Exception:  # noqa: BLE001
            logger.warning("celery unavailable; running retried analysis in-process")

    def work() -> None:
        from app.services.orchestrator.graph import run_analysis

        with SessionLocal() as db:
            try:
                run_analysis(db, project_id, run_id, depth=depth, resume=True)
            except Exception:  # noqa: BLE001 - the run row records the failure
                logger.exception("retried analysis failed for %s", project_id)

    threading.Thread(target=work, daemon=True).start()


@router.post("/runs/{run_id}/retry", status_code=status.HTTP_202_ACCEPTED)
def retry_run(run_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
              ctx: AdminContext = Depends(require("runs.manage"))) -> dict:
    run = db.get(AgentRun, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found.")
    if run.status not in ("failed",):
        raise HTTPException(status.HTTP_409_CONFLICT, "Only failed runs can be retried.")
    if run.agent_name != "analysis":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only full analyses can be retried from here; ask the user to rerun this step.")
    project = db.get(Project, run.project_id)
    active = db.scalar(select(AgentRun).where(AgentRun.project_id == project.id, AgentRun.agent_name == "analysis",
                                              AgentRun.status.in_(("queued", "running"))))
    if active is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "An analysis is already running for this project.")
    depth = (run.input_ref or {}).get("depth") or project.help_level
    new = AgentRun(project_id=project.id, version_id=project.current_version_id, agent_name="analysis",
                   status="queued", input_ref={**(run.input_ref or {}), "resume": True, "retry_of": str(run.id),
                                               "retried_by_admin": str(ctx.id)})
    db.add(new)
    project.status = "analysing"
    db.flush()
    audit_admin(db, request, ctx, "run.retried", "run", run.id, after={"new_run_id": str(new.id)})
    db.commit()
    _start_analysis(project.id, new.id, depth)
    return {"run_id": str(new.id), "status": "queued"}


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
               ctx: AdminContext = Depends(require("runs.manage"))) -> dict:
    """Marks a stuck run failed so the user can start again. A worker still busy with it is not
    interrupted; its result is simply no longer awaited."""
    run = db.get(AgentRun, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found.")
    if run.status not in ("queued", "running", "retrying"):
        raise HTTPException(status.HTTP_409_CONFLICT, "Only queued or running runs can be cancelled.")
    before = {"status": run.status}
    run.status, run.finished_at = "failed", _now()
    run.error_message = "Cancelled by IdeaForm support."
    project = db.get(Project, run.project_id)
    if project is not None and project.status == "analysing":
        project.status = "ready"
    audit_admin(db, request, ctx, "run.cancelled", "run", run.id, before=before, after={"status": "failed"})
    db.commit()
    return run_row(run)


@router.get("/scrape-jobs")
def list_scrape_jobs(page: Page = Depends(), status_: str | None = Query(None, alias="status"),
                     db: Session = Depends(get_db), ctx: AdminContext = Depends(require("projects.read"))) -> dict:
    query = select(ScrapeJob).order_by(ScrapeJob.created_at.desc())
    if status_:
        query = query.where(ScrapeJob.status == status_)
    return paginate(db, query, page, lambda row: snapshot(row[0], (
        "id", "project_id", "run_id", "adapter", "status", "pages_requested", "pages_fetched", "pages_rejected",
        "error_message", "started_at", "finished_at", "created_at")))


@router.post("/scrape-jobs/{job_id}/cancel")
def cancel_scrape_job(job_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                      ctx: AdminContext = Depends(require("runs.manage"))) -> dict:
    job = db.get(ScrapeJob, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Scrape job not found.")
    if job.status not in ("queued", "running"):
        raise HTTPException(status.HTTP_409_CONFLICT, "Only queued or running jobs can be cancelled.")
    before = {"status": job.status}
    job.status, job.finished_at = "cancelled", _now()
    audit_admin(db, request, ctx, "scrape_job.cancelled", "scrape_job", job.id, before=before, after={"status": "cancelled"})
    db.commit()
    return {"ok": True}


@router.post("/scrape-jobs/{job_id}/retry", status_code=status.HTTP_202_ACCEPTED)
def retry_scrape_job(job_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                     ctx: AdminContext = Depends(require("runs.manage"))) -> dict:
    """Scrape jobs belong to an analysis: retrying one resumes that analysis."""
    job = db.get(ScrapeJob, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Scrape job not found.")
    run = db.get(AgentRun, job.run_id) if job.run_id else None
    while run is not None and run.parent_run_id is not None:
        run = db.get(AgentRun, run.parent_run_id)
    if run is None or run.status != "failed":
        raise HTTPException(status.HTTP_409_CONFLICT, "This job has no failed analysis to resume.")
    return retry_run(run.id, request, db, ctx)


__all__ = ["router", "timedelta"]
