"""Project CRUD, requirements editing and the extraction trigger."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.config import get_settings
from app.db.session import get_db
from app.models.agent import AgentRun
from app.models.project import Project, ProjectRequirement, ProjectVersion
from app.models.user import User
from app.schemas.project import (
    AnalysisState,
    ProjectCreate,
    ProjectDetail,
    ProjectOut,
    ProjectUpdate,
    RequirementCreate,
    RequirementOut,
    RequirementUpdateRequest,
    VersionOut,
)
from app.services.llm.base import LLMError
from app.services.nlp.autocomplete import derive_title
from app.services.nlp.extraction import with_category
from app.services.quota import ensure_within_quota

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects", tags=["projects"])


def get_owned_project(
    project_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Project:
    project = db.get(Project, project_id)
    if project is None or project.user_id != current_user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found.")
    return project


def current_version(db: Session, project: Project) -> ProjectVersion | None:
    if project.current_version_id is not None:
        version = db.get(ProjectVersion, project.current_version_id)
        if version is not None:
            return version
    return db.scalar(
        select(ProjectVersion)
        .where(ProjectVersion.project_id == project.id)
        .order_by(ProjectVersion.version_no.desc())
        .limit(1)
    )


def _requirements(db: Session, version: ProjectVersion | None) -> list[ProjectRequirement]:
    if version is None:
        return []
    return list(
        db.scalars(
            select(ProjectRequirement)
            .where(ProjectRequirement.version_id == version.id)
            # created_at ties when rows are inserted in one transaction
            .order_by(ProjectRequirement.created_at, ProjectRequirement.id)
        ).all()
    )


def mark_spec_changed(version: ProjectVersion) -> None:
    """The specification of this version changed: the analysis updates itself to match."""
    version.spec_changed_at = datetime.now(timezone.utc)


def _progress_at(db: Session, project: Project, version: ProjectVersion, evaluation) -> datetime | None:
    """The newest result of any step for this version (one cheap query per kind)."""
    from app.models.agent import ProjectArtifact
    from app.models.research import ResearchSource

    times = [
        evaluation.created_at if evaluation is not None else None,
        db.scalar(select(func.max(ProjectArtifact.created_at)).where(ProjectArtifact.version_id == version.id)),
        db.scalar(select(func.max(ResearchSource.created_at)).where(ResearchSource.project_id == project.id)),
        # any finished step (preliminary scores, source insights) also refreshes the open page
        db.scalar(select(func.max(AgentRun.finished_at)).where(
            AgentRun.project_id == project.id, AgentRun.status == "succeeded",
            AgentRun.agent_name != "analysis")),
    ]
    known = [t for t in times if t is not None]
    return max(known) if known else None


def analysis_state(db: Session, project: Project, version: ProjectVersion | None) -> AnalysisState:
    """What the automatic pipeline has finished for this version, and what it is doing now."""
    from app.schemas.blueprint import applicable_types
    from app.services.blueprint.agent import latest_artifacts
    from app.services.evaluation.agent import latest_evaluation

    state = AnalysisState()
    if version is None:
        return state
    evaluation = latest_evaluation(db, version.id, final_only=True)
    state.evaluated = evaluation is not None
    state.spec_changed_at = version.spec_changed_at
    # changed after the last evaluation: scores and blueprint no longer match the requirements
    state.stale = bool(evaluation is not None and version.spec_changed_at
                       and version.spec_changed_at > evaluation.created_at)
    if project.help_level in ("blueprint", "everything"):
        have = latest_artifacts(db, version.id)
        wanted = list(applicable_types(project.category))
        if project.help_level == "blueprint":
            wanted = [t for t in wanted if t not in ("roadmap", "launch_plan")]
        state.blueprint_missing = [t for t in wanted if t not in have]
    state.complete = state.evaluated and not state.blueprint_missing and not state.stale
    state.progress_at = _progress_at(db, project, version, evaluation)
    runs = db.scalars(
        select(AgentRun).where(AgentRun.project_id == project.id, AgentRun.agent_name == "analysis")
        .order_by(AgentRun.started_at.desc().nulls_first()).limit(1)
    ).all()
    if runs:
        last = runs[0]
        state.last_run_id, state.last_run_status = last.id, last.status
        state.last_run_finished_at = last.finished_at
        state.last_run_stopped = (last.output_ref or {}).get("stopped") if isinstance(last.output_ref, dict) else None
        if last.status in ("queued", "running"):
            state.active_run_id = last.id
    return state


def _detail(db: Session, project: Project) -> ProjectDetail:
    version = current_version(db, project)
    detail = ProjectDetail.model_validate(project)
    detail.version = VersionOut.model_validate(version) if version else None
    detail.requirements = [RequirementOut.model_validate(r) for r in _requirements(db, version)]
    detail.analysis = analysis_state(db, project, version)
    return detail


@router.get("", response_model=list[ProjectOut])
def list_projects(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
) -> list[Project]:
    return list(
        db.scalars(
            select(Project)
            .where(Project.user_id == current_user.id)
            .order_by(Project.updated_at.desc())
        ).all()
    )


@router.post("", response_model=ProjectDetail, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ProjectDetail:
    from app.services.usage import ensure_plan_project_limit

    ensure_plan_project_limit(db, current_user)
    title = (payload.title or "").strip()
    if len(title) < 3:
        if payload.expertise != "non_technical":
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "A project title is required.")
        title = derive_title(payload.idea_text)  # renamed by IdeaForm after understanding
    project = Project(
        user_id=current_user.id,
        title=title,
        # without a choice this is a placeholder until understanding classifies the idea
        category=payload.category or "software",
        category_chosen=payload.category is not None,
        # a non-technical user is not asked how deep to go: IdeaForm does everything
        help_level="everything" if payload.expertise == "non_technical" else payload.help_level,
        expertise=payload.expertise,
        location=(payload.location or "").strip() or None,
    )
    db.add(project)
    db.flush()

    version = ProjectVersion(project_id=project.id, version_no=1, idea_text=payload.idea_text)
    db.add(version)
    db.flush()
    project.current_version_id = version.id

    db.commit()
    db.refresh(project)
    return _detail(db, project)


@router.get("/{project_id}", response_model=ProjectDetail)
def read_project(
    project: Project = Depends(get_owned_project), db: Session = Depends(get_db)
) -> ProjectDetail:
    return _detail(db, project)


@router.patch("/{project_id}", response_model=ProjectOut)
def update_project(
    payload: ProjectUpdate,
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
) -> Project:
    values = payload.model_dump(exclude_unset=True, exclude_none=True)
    spec_fields = {k for k in ("location", "category") if k in values and values[k] != getattr(project, k)}
    for field, value in values.items():
        setattr(project, field, value)
    version = current_version(db, project) if spec_fields or "category" in values else None
    if "category" in values:
        project.category_chosen = True
        if version is not None and version.structured_idea is not None:
            # what was understood carries the category to retrieval and the prompts
            version.structured_idea = with_category(version.structured_idea, project.category)
    if spec_fields:  # the launch plan and the evaluation depend on these
        if version is not None:
            mark_spec_changed(version)
    db.commit()
    db.refresh(project)
    return project


@router.delete(
    "/{project_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None
)
def delete_project(
    project: Project = Depends(get_owned_project), db: Session = Depends(get_db)
) -> None:
    db.delete(project)
    db.commit()


@router.get("/{project_id}/requirements", response_model=list[RequirementOut])
def list_requirements(
    project: Project = Depends(get_owned_project), db: Session = Depends(get_db)
) -> list[ProjectRequirement]:
    return _requirements(db, current_version(db, project))


@router.patch("/{project_id}/requirements", response_model=list[RequirementOut])
def update_requirements(
    payload: RequirementUpdateRequest,
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
) -> list[ProjectRequirement]:
    version = _version_or_409(db, project)

    rows = {row.id: row for row in _requirements(db, version)}
    missing = [patch.id for patch in payload.requirements if patch.id not in rows]
    if missing:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"Requirements not in this project: {', '.join(str(m) for m in missing)}",
        )

    changed = False
    for patch in payload.requirements:
        row = rows[patch.id]
        edited_text = patch.description is not None and patch.description.strip() != row.description
        edited_prio = patch.priority is not None and patch.priority != row.priority
        # a research suggestion that is added becomes part of the specification
        added = patch.confirmed and row.source == "research" and not row.confirmed
        changed = changed or edited_text or edited_prio or bool(added)
        if patch.description is not None:
            row.description = patch.description
        if patch.req_type is not None:
            row.req_type = patch.req_type
        if patch.priority is not None:
            row.priority = patch.priority
        if patch.confirmed is not None:
            row.confirmed = patch.confirmed
        edited = patch.description is not None or patch.priority is not None
        # accepting a research suggestion as it is keeps its label and evidence
        if edited or row.source != "research":
            row.source = "user"

    if changed:
        mark_spec_changed(version)
    db.commit()
    return _requirements(db, version)


def _suggestions(version: ProjectVersion) -> list[dict]:
    return list((version.structured_idea or {}).get("requirement_suggestions") or [])


def _set_suggestion_status(version: ProjectVersion, suggestion_id: str, status_: str) -> bool:
    # copies: SQLAlchemy only saves JSONB that compares unequal to what it loaded
    items = [dict(item) for item in _suggestions(version)]
    found = False
    for item in items:
        if str(item.get("id")) == suggestion_id:
            item["status"] = status_
            found = True
    if found:
        # reassign so the JSONB change is saved
        version.structured_idea = {**(version.structured_idea or {}), "requirement_suggestions": items}
    return found


@router.post(
    "/{project_id}/requirements",
    response_model=list[RequirementOut],
    status_code=status.HTTP_201_CREATED,
)
def add_requirement(
    payload: RequirementCreate,
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
) -> list[ProjectRequirement]:
    """Add a requirement the user wrote, or one of the suggested next requirements."""
    version = _version_or_409(db, project)
    description = payload.description.strip()
    taken = {r.description.strip().lower() for r in _requirements(db, version)}
    if payload.suggestion_id and not _set_suggestion_status(version, payload.suggestion_id, "added"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Suggestion not found.")
    if description.lower() not in taken:
        db.add(
            ProjectRequirement(
                version_id=version.id,
                req_type=payload.req_type,
                description=description,
                priority=payload.priority,
                source="user",  # the user chose it, so regeneration keeps it
                confirmed=True,
            )
        )
        mark_spec_changed(version)
    db.commit()
    return _requirements(db, version)


@router.delete("/{project_id}/requirements/{requirement_id}", response_model=list[RequirementOut])
def delete_requirement(
    requirement_id: uuid.UUID,
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
) -> list[ProjectRequirement]:
    version = _version_or_409(db, project)
    row = db.get(ProjectRequirement, requirement_id)
    if row is None or row.version_id != version.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Requirement not in this project.")
    if not (row.source == "research" and not row.confirmed):
        mark_spec_changed(version)  # removing an active row changes the spec; a dismissed suggestion does not
    db.delete(row)
    db.commit()
    return _requirements(db, version)


@router.post("/{project_id}/requirements/suggestions", response_model=ProjectDetail)
def refresh_suggestions(
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ProjectDetail:
    """Ask for a fresh set of suggested next requirements (one fast model call)."""
    from app.services.nlp import pipeline

    version = _version_or_409(db, project)
    if version.structured_idea is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Run extraction first.")
    ensure_within_quota(db, current_user)
    suggestions, result = pipeline.build_suggestions(db, version)
    if result is None:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not suggest requirements right now.")
    pipeline.store_suggestions(version, suggestions)
    db.add(
        AgentRun(
            project_id=project.id,
            version_id=version.id,
            agent_name="requirements",
            status="succeeded",
            input_ref={"version_id": str(version.id), "task": "suggestions"},
            output_ref={"suggestions": len(suggestions)},
            model_name=result.model,
            tokens_in=result.tokens_in,
            tokens_out=result.tokens_out,
        )
    )
    db.commit()
    db.refresh(project)
    return _detail(db, project)


@router.post(
    "/{project_id}/requirements/suggestions/{suggestion_id}/dismiss",
    response_model=ProjectDetail,
)
def dismiss_suggestion(
    suggestion_id: str,
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
) -> ProjectDetail:
    version = _version_or_409(db, project)
    if not _set_suggestion_status(version, suggestion_id, "dismissed"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Suggestion not found.")
    db.commit()
    db.refresh(project)
    return _detail(db, project)


def _dispatch(
    db: Session,
    project: Project,
    version: ProjectVersion,
    agent_name: str,
    task_name: str,
    options: dict | None = None,
) -> dict[str, str]:
    """Create an ``agent_runs`` row and queue it on Celery, or run it inline."""
    options = options or {}
    run = AgentRun(
        project_id=project.id,
        version_id=version.id,
        agent_name=agent_name,
        status="queued",
        input_ref={"version_id": str(version.id), **options},
    )
    db.add(run)
    project.status = "analysing"
    db.commit()
    db.refresh(run)

    if not get_settings().jobs_inline:
        try:
            from app.worker import tasks

            getattr(tasks, task_name).delay(str(project.id), str(run.id), **options)
            return {"run_id": str(run.id), "status": "queued"}
        except Exception:  # broker unavailable: run here so the endpoint still works
            logger.warning("celery unavailable, running %s inline for %s", agent_name, project.id)

    from app.services.blueprint.agent import run_blueprint
    from app.services.evaluation.advisor import run_advice
    from app.services.evaluation.agent import run_evaluation
    from app.services.evaluation.improve import run_improvement
    from app.services.nlp import pipeline
    from app.services.research.agent import run_research

    runner = {
        "understand_idea": pipeline.run_understanding,
        "regenerate_requirements": pipeline.run_requirements,
        "research_project": run_research,
        "evaluate_project": run_evaluation,
        "improve_project": run_improvement,
        "generate_blueprint": run_blueprint,
        "advise_project": run_advice,
    }[task_name]
    stage = "Extraction" if agent_name in ("understanding", "requirements") else agent_name.capitalize()
    try:
        runner(db, project.id, run.id, **options)
    except LLMError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"{stage} failed: {exc}") from exc
    except Exception as exc:  # noqa: BLE001 - run row already records the failure
        logger.exception("%s failed for %s", agent_name, project.id)
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, f"{agent_name.capitalize()} failed: {exc}"
        ) from exc
    return {"run_id": str(run.id), "status": "succeeded"}


def _version_or_409(db: Session, project: Project) -> ProjectVersion:
    version = current_version(db, project)
    if version is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Project has no idea version yet.")
    return version


@router.post("/{project_id}/understand", status_code=status.HTTP_202_ACCEPTED)
def understand_project(
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    """Queue category classification + structured extraction for the current version."""
    version = _version_or_409(db, project)
    ensure_within_quota(db, current_user)
    return _dispatch(db, project, version, "understanding", "understand_idea")


@router.post("/{project_id}/requirements/regenerate", status_code=status.HTTP_202_ACCEPTED)
def regenerate_requirements(
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    """Re-extract requirements for the current version, keeping user-edited or confirmed rows."""
    version = _version_or_409(db, project)
    ensure_within_quota(db, current_user)
    return _dispatch(db, project, version, "requirements", "regenerate_requirements")
