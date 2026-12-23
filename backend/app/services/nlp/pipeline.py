"""Natural language understanding: classification, extraction, persistence."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import logging

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models.agent import AgentRun
from app.models.project import Project, ProjectRequirement, ProjectVersion
from app.schemas.nlp import IdeaClassification, RequirementItem
from app.services.nlp import clarity
from app.services.nlp.autocomplete import autocomplete_spec, derive_title, merge_requirements
from app.services.nlp.provenance import is_marked, stated_in, stated_text, without_open_questions
from app.services.nlp.extraction import (
    chosen_classification,
    classify_idea,
    extract_idea,
    extract_requirements,
    suggest_requirements,
)
from app.services.llm.base import LLMResult

logger = logging.getLogger(__name__)

MIN_SPEC_REQUIREMENTS = 8


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _start_run(db: Session, run_id: uuid.UUID | None) -> AgentRun | None:
    run = db.get(AgentRun, run_id) if run_id else None
    if run is not None:
        run.status = "running"
        run.started_at = _utcnow()
        db.commit()
    return run


def _fail_run(
    db: Session,
    project: Project,
    run_id: uuid.UUID | None,
    exc: Exception,
    project_status: str = "failed",
) -> None:
    db.rollback()
    project.status = project_status
    if run_id is not None:
        failed_run = db.get(AgentRun, run_id)
        if failed_run is not None:
            failed_run.status = "failed"
            failed_run.finished_at = _utcnow()
            failed_run.error_message = str(exc)[:2_000]
    db.commit()


def _load(db: Session, project_id: uuid.UUID) -> tuple[Project, ProjectVersion]:
    project = db.get(Project, project_id)
    if project is None:
        raise ValueError(f"Project {project_id} not found")
    version = (
        db.get(ProjectVersion, project.current_version_id)
        if project.current_version_id
        else None
    )
    if version is None:
        raise ValueError("Project has no idea version")
    return project, version


def _priority(project: Project, item: RequirementItem) -> str:
    # a technical user's own words decide what is a must; for a non-technical user
    # IdeaForm sets the priorities itself (security and core journeys can be musts)
    if is_non_technical(project):
        return item.priority
    return clarity.calibrate_priority(item.priority, item.source)


def _sum_results(results: list[LLMResult]) -> LLMResult:
    return LLMResult(
        text="",
        model=results[0].model,
        tokens_in=sum(r.tokens_in for r in results),
        tokens_out=sum(r.tokens_out for r in results),
    )


def is_non_technical(project: Project) -> bool:
    return getattr(project, "expertise", "technical") == "non_technical"


def _classify(project: Project, version: ProjectVersion) -> tuple[IdeaClassification, LLMResult | None]:
    """The category the user picked, or the model's reading of their words when they picked none."""
    if getattr(project, "category_chosen", False):
        return chosen_classification(project.category), None
    return classify_idea(_user_text(version))


def _user_text(version: ProjectVersion) -> str:
    """The founder's own words: kept aside once the brief has replaced ``idea_text``.

    An improved prompt also holds IdeaForm's assumptions; those are never the user's words."""
    stored = (version.structured_idea or {}).get("user_text")
    return stored if isinstance(stored, str) and stored.strip() else stated_text(version.idea_text)


def _checked_sources(items: list[RequirementItem], user_text: str) -> list[RequirementItem]:
    """"From your words" must be true: a row counts as extracted only when the user's own text
    carries most of its key words; everything else is IdeaForm's suggestion."""
    return [
        item if item.source != "extracted" or stated_in(item.description, user_text)
        else item.model_copy(update={"source": "ai_suggestion"})
        for item in items
    ]


def _extract_requirements_for_technical(
    version: ProjectVersion, structured: dict | None
) -> tuple[list[RequirementItem], LLMResult]:
    requirements, result = extract_requirements(version.idea_text, structured)
    if is_marked(version.idea_text):  # an improved prompt: its assumptions are not the user's words
        requirements = _checked_sources(requirements, _user_text(version))
    return requirements, result


def active_requirements(version: ProjectVersion) -> list[ProjectRequirement]:
    """The rows the project stands on, must first. A research suggestion a technical user has
    not accepted yet (source 'research', unconfirmed) is not part of the specification."""
    return sorted(
        (r for r in version.requirements if not (r.source == "research" and not r.confirmed)),
        key=lambda r: ({"must": 0, "should": 1, "could": 2}.get(r.priority or "", 3), r.req_type),
    )


def requirement_lines(version: ProjectVersion) -> list[str]:
    """The version's requirement set as one line each, for prompts (the NLP 'brain')."""
    return [f"[{r.priority or 'should'}] {r.req_type}: {r.description}" for r in active_requirements(version)]


def requirement_dicts(version: ProjectVersion) -> list[dict]:
    """The requirement set that steers retrieval (``knowledge.focus``).

    Rows that came from research are left out: letting research findings decide what counts
    as relevant would make the same sources justify themselves in a loop."""
    return [{"description": r.description, "priority": r.priority}
            for r in active_requirements(version) if r.source != "research"]


def adopt_location(project: Project, candidate: str | None, user_text: str) -> None:
    """Take the NLP-found location when the project has none, but only if the user said it.

    The place drives the launch plan's search for local incubators, grants and rules, so a
    model guess ("Austin, Texas" for an idea that names no place) must never become it.
    """
    place = (candidate or "").strip()
    if project.location or not place:
        return
    said = user_text.lower()
    parts = [p.strip().lower() for p in place.split(",") if len(p.strip()) >= 3]
    if parts and any(p in said for p in parts):
        project.location = place[:200]


EVIDENCE_PASSAGES = 6
def _evidence_for(db: Session, project: Project, query: str) -> tuple[str, int]:
    """RAG: the knowledge-base passages (KB-A/B and this project's KB-C) most relevant to the idea.

    Retrieval problems never block understanding: the spec is then written from the words alone.
    """
    from app.services.knowledge.retrieval import Scope, format_evidence, search

    try:
        passages = search(
            db,
            query[:800],
            scope=Scope(user_id=project.user_id, project_id=project.id),
            k=EVIDENCE_PASSAGES,
        )
    except Exception:  # noqa: BLE001 - an empty or unavailable index is not an error here
        db.rollback()
        return "", 0
    return format_evidence(passages, max_chars=450), len(passages)


def _complete_for_non_technical(
    db: Session, project: Project, version: ProjectVersion, category: str
) -> tuple[dict, list[RequirementItem], list[LLMResult]]:
    """Decide every detail for a non-technical user: brief, answers, full requirements.

    The 'brain' is the NLP result plus RAG: the founder's words, the current specification
    (after improvement rounds) and the knowledge-base evidence retrieved for the idea.
    The brief becomes the version's ``idea_text`` so research, evaluation and the blueprint
    all work from the complete specification; the user's own words stay in ``user_text``.
    """
    user_text = _user_text(version)
    # an improved version already holds a fuller specification: build on it, not from scratch
    # (an improved prompt is one too: its assumptions are kept as decisions, not as their words)
    current_spec = (
        without_open_questions(version.idea_text) if version.idea_text.strip() != user_text.strip() else ""
    )
    evidence, evidence_used = _evidence_for(db, project, f"{project.title}. {user_text}")
    spec, spec_result = autocomplete_spec(
        user_text, category, evidence=evidence, current_spec=current_spec,
        location=project.location or "",
    )
    results = [spec_result]
    spec.requirements = _checked_sources(spec.requirements, user_text)
    brief = spec.brief.strip()
    if len(brief) >= max(20, len(user_text.strip()) // 2):
        version.idea_text = brief
    requirements = list(spec.requirements)
    if len(requirements) < MIN_SPEC_REQUIREMENTS:
        extracted, req_result = extract_requirements(version.idea_text)
        results.append(req_result)
        requirements = merge_requirements(spec, extracted)
    if spec.title.strip() and project.title == derive_title(user_text):
        project.title = spec.title.strip()[:200]
    adopt_location(project, spec.location, user_text)
    extra = {
        "user_text": user_text,
        "auto_completed": {
            "answers": [a.model_dump() for a in spec.answers],
            "decisions": spec.decisions,
            "evidence_used": evidence_used,
            "built_on_previous": bool(current_spec),
        },
    }
    return extra, requirements, results


def _keep_user_rows(db: Session, version: ProjectVersion, *, replace_confirmed: bool = False) -> set[str]:
    """Delete the rows a fresh extraction replaces; return the descriptions of the rows kept.

    Rows the user wrote or edited (``source='user'``) and research findings always stay. A
    technical user's confirmed rows are theirs and stay too; a non-technical user's rows were
    all confirmed by IdeaForm, so ``replace_confirmed`` swaps them for the fresh specification.
    """
    stale = (
        delete(ProjectRequirement)
        .where(ProjectRequirement.version_id == version.id)
        .where(func.coalesce(ProjectRequirement.source, "extracted").not_in(("user", "research")))
    )
    if not replace_confirmed:
        stale = stale.where(ProjectRequirement.confirmed.is_(False))
    db.execute(stale)
    return {
        r.description.strip().lower()
        for r in db.scalars(
            select(ProjectRequirement).where(ProjectRequirement.version_id == version.id)
        )
    }


def build_suggestions(db: Session, version: ProjectVersion) -> tuple[list[dict], object | None]:
    """Suggested next requirements for the gaps in ``missing_information``.

    Returns plain dicts (stored inside ``structured_idea``) and the LLM result, or an empty
    list when the call fails: suggestions are helpful, never required.
    """
    existing = [
        r.description
        for r in db.scalars(
            select(ProjectRequirement).where(ProjectRequirement.version_id == version.id)
        )
    ]
    try:
        items, result = suggest_requirements(version.idea_text, version.structured_idea, existing)
    except Exception as exc:  # noqa: BLE001
        logger.warning("requirement suggestions failed for version %s: %s", version.id, exc)
        return [], None
    return [
        {
            "id": str(uuid.uuid4()),
            "req_type": s.req_type,
            "description": s.description.strip(),
            "priority": clarity.calibrate_priority(s.priority, "ai_suggestion"),
            "addresses": s.addresses.strip(),
            "rationale": s.rationale.strip(),
            "status": "open",
        }
        for s in items
    ], result


def _suggest_if_technical(db: Session, project: Project, version: ProjectVersion):
    """Suggested next requirements are for a technical user to choose from; a non-technical
    user's specification is already complete (IdeaForm decided every detail)."""
    if is_non_technical(project) or version.structured_idea is None:
        return [], None
    db.flush()
    suggestions, result = build_suggestions(db, version)
    store_suggestions(version, suggestions)
    return suggestions, result


def store_suggestions(version: ProjectVersion, suggestions: list[dict]) -> None:
    """Replace the open suggestions; added or dismissed ones stay as history."""
    structured = dict(version.structured_idea or {})
    decided = [s for s in structured.get("requirement_suggestions") or [] if s.get("status") != "open"]
    structured["requirement_suggestions"] = decided + suggestions
    version.structured_idea = structured  # reassign so the JSONB change is saved


def run_requirements(
    db: Session, project_id: uuid.UUID, run_id: uuid.UUID | None = None
) -> dict:
    """Re-extract requirements for the current version.

    Rows the user edited (``source='user'``) or confirmed are kept; every other
    row is replaced by the fresh extraction.
    """
    project, version = _load(db, project_id)
    # a failed regeneration leaves the earlier extraction intact
    status_on_failure = "ready" if version.structured_idea is not None else "failed"
    run = _start_run(db, run_id)

    try:
        if is_non_technical(project):
            extra, requirements, results = _complete_for_non_technical(
                db, project, version, project.category
            )
            version.structured_idea = {**(version.structured_idea or {}), **extra}
            result = results[0]
        else:
            requirements, result = _extract_requirements_for_technical(version, version.structured_idea)
        kept = _keep_user_rows(db, version, replace_confirmed=is_non_technical(project))
        added = 0
        for item in requirements:
            if item.description.strip().lower() in kept:
                continue
            db.add(
                ProjectRequirement(
                    version_id=version.id,
                    req_type=item.req_type,
                    description=item.description,
                    priority=_priority(project, item),
                    source=item.source,
                    confirmed=is_non_technical(project),
                )
            )
            added += 1

        version.spec_changed_at = _utcnow()  # regenerated requirements: the analysis must follow
        suggestions, sug_result = _suggest_if_technical(db, project, version)
        project.status = "ready"
        if run is not None:
            run.status = "succeeded"
            run.finished_at = _utcnow()
            run.model_name = result.model
            run.tokens_in = result.tokens_in + (sug_result.tokens_in if sug_result else 0)
            run.tokens_out = result.tokens_out + (sug_result.tokens_out if sug_result else 0)
            run.output_ref = {
                "requirements_added": added,
                "requirements_kept": len(kept),
                "suggestions": len(suggestions),
            }
        db.commit()
        return {"requirements_added": added, "requirements_kept": len(kept)}

    except Exception as exc:
        _fail_run(db, project, run_id, exc, status_on_failure)
        raise


def run_understanding(
    db: Session, project_id: uuid.UUID, run_id: uuid.UUID | None = None
) -> dict:
    """Fill ``structured_idea`` and requirements for a project's current version."""
    project, version = _load(db, project_id)
    run = _start_run(db, run_id)

    try:
        non_technical = is_non_technical(project)
        classification, cls_result = _classify(project, version)
        extra: dict = {}
        if non_technical:
            # IdeaForm decides the details itself: no questions, no review step
            extra, requirements, extra_results = _complete_for_non_technical(
                db, project, version, classification.category
            )
            req_result = _sum_results(extra_results)
        structured, idea_result = extract_idea(version.idea_text, classification.category)
        if not non_technical:
            requirements, req_result = _extract_requirements_for_technical(
                version, {**structured.model_dump(), "category": classification.category}
            )

        if non_technical:
            assessed = {
                "vague": False,
                "reasons": [],
                "questions": [],
                "auto_completed": True,
            }
        else:
            # UC-1 alternate flow: a vague idea gets clarifying questions instead of guesses
            assessed = clarity.assess(
                version.idea_text, structured.model_dump(), classification.confidence
            )
        version.structured_idea = {
            **structured.model_dump(),
            "category": classification.category,  # the extraction may echo another one
            "classification": classification.model_dump(),
            "clarity": assessed,
            **extra,
        }
        project.category = classification.category
        adopt_location(project, structured.location, _user_text(version))

        # requirements the user confirmed, wrote or edited survive a re-run (technical user);
        # a non-technical user's rows are IdeaForm's own and are replaced by the fresh spec
        kept = _keep_user_rows(db, version, replace_confirmed=non_technical)
        for item in requirements:
            if item.description.strip().lower() in kept:
                continue
            db.add(
                ProjectRequirement(
                    version_id=version.id,
                    req_type=item.req_type,
                    description=item.description,
                    priority=_priority(project, item),
                    source=item.source,
                    # a non-technical user does not confirm rows: IdeaForm has decided them
                    confirmed=non_technical,
                )
            )

        version.spec_changed_at = _utcnow()
        suggestions, sug_result = _suggest_if_technical(db, project, version)
        project.status = "ready"
        if run is not None:
            run.status = "succeeded"
            run.finished_at = _utcnow()
            run.model_name = idea_result.model
            extra_in = sug_result.tokens_in if sug_result else 0
            extra_out = sug_result.tokens_out if sug_result else 0
            if cls_result is not None:
                extra_in += cls_result.tokens_in
                extra_out += cls_result.tokens_out
            run.tokens_in = idea_result.tokens_in + req_result.tokens_in + extra_in
            run.tokens_out = idea_result.tokens_out + req_result.tokens_out + extra_out
            run.output_ref = {
                "category": classification.category,
                "requirements": len(requirements),
                "requirements_kept": len(kept),
                "suggestions": len(suggestions),
            }
        db.commit()
        return {"category": classification.category, "requirements": len(requirements)}

    except Exception as exc:
        _fail_run(db, project, run_id, exc)
        raise
