"""Blueprint generation (Phase 4): Product Design Agent, Technical Architect Agent and the
document generators, with per-section regeneration and versioned storage.

Steps:

1. Make sure the version has a structured idea (runs understanding first if not).
2. Collect inputs: the idea and its requirements, the latest evaluation (optional), and
   KB-B technical references for the architecture, schema and API sections.
3. Generate the requested sections in dependency order (``generators.ORDER``). A section's
   inputs are the newest stored versions of the sections it depends on, so regenerating one
   section redoes nothing else.
4. Store every section as a new ``project_artifacts`` row (``artifact_version`` + 1) with the
   rendered Markdown, the structured data, what it was built on, and the run that made it.
"""

from __future__ import annotations

import re

import logging
import time
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.agent import AgentRun, ProjectArtifact
from app.models.project import Project, ProjectRequirement, ProjectVersion
from app.schemas.blueprint import ARTIFACT_TITLES, BLUEPRINT_TYPES, ArtifactOut, PremisesPlan, applicable_types
from app.schemas.places import GeoPlace
from app.services.blueprint import generators
from app.services.blueprint.generators import Context, Upstream, Usage
from app.services.blueprint.prompts import PROMPT_VERSION
from app.services.evaluation.agent import _understand_first, latest_evaluation
from app.services.knowledge.focus import build_profile, focused_text
from app.services.knowledge.retrieval import Filters, Scope, search, search_many
from app.services.llm import get_llm
from app.services.nlp.pipeline import _fail_run, _load, _start_run
from app.services.places import areas, ecosystem, rentals
from app.services.places import needs as place_needs
from app.services.research import discovery, openweb

logger = logging.getLogger(__name__)

MAX_REFERENCES = 8
REFS_PER_QUERY = 3


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------ stored sections


def latest_artifacts(db: Session, version_id: uuid.UUID) -> dict[str, ProjectArtifact]:
    """The newest row of every blueprint section of a version."""
    rows = db.scalars(
        select(ProjectArtifact)
        .where(ProjectArtifact.version_id == version_id)
        .where(ProjectArtifact.artifact_type.in_(BLUEPRINT_TYPES))
        .order_by(ProjectArtifact.artifact_type, ProjectArtifact.artifact_version.desc())
    ).all()
    latest: dict[str, ProjectArtifact] = {}
    for row in rows:
        latest.setdefault(row.artifact_type, row)
    return latest


def next_version_no(db: Session, version_id: uuid.UUID, artifact_type: str) -> int:
    current = db.scalar(
        select(func.max(ProjectArtifact.artifact_version))
        .where(ProjectArtifact.version_id == version_id)
        .where(ProjectArtifact.artifact_type == artifact_type)
    )
    return (current or 0) + 1


def _upstream(row: ProjectArtifact) -> Upstream:
    return Upstream(
        artifact_type=row.artifact_type,
        version=row.artifact_version,
        data=row.data,
        content=row.content,
        edited=bool(row.edited_by_user),
    )


def artifact_out(row: ProjectArtifact, latest: dict[str, ProjectArtifact] | None = None) -> ArtifactOut:
    stale = []
    if latest:
        for dep, version in ((row.data or {}).get("based_on") or {}).items():
            newer = latest.get(dep)
            if newer is not None and newer.artifact_version > int(version):
                stale.append(dep)
    return ArtifactOut(
        id=row.id,
        artifact_type=row.artifact_type,
        title=ARTIFACT_TITLES.get(row.artifact_type, row.artifact_type),
        format=row.format,
        content=row.content,
        data=row.data,
        artifact_version=row.artifact_version,
        edited_by_user=bool(row.edited_by_user),
        instructions=row.instructions,
        run_id=row.run_id,
        created_at=row.created_at,
        stale_inputs=stale,
    )


def save_edit(db: Session, row: ProjectArtifact, content: str) -> ProjectArtifact:
    """A user edit never overwrites: it becomes the next version of the section."""
    edited = ProjectArtifact(
        version_id=row.version_id,
        artifact_type=row.artifact_type,
        format=row.format,
        content=content,
        artifact_version=next_version_no(db, row.version_id, row.artifact_type),
        edited_by_user=True,
        data=row.data,
        run_id=None,
    )
    db.add(edited)
    db.commit()
    db.refresh(edited)
    return edited


# ------------------------------------------------------------------ inputs


def _requirements(db: Session, version_id: uuid.UUID) -> list[dict]:
    rows = db.scalars(
        select(ProjectRequirement)
        .where(ProjectRequirement.version_id == version_id)
        .order_by(ProjectRequirement.confirmed.desc(), ProjectRequirement.created_at)
    ).all()
    return [
        {"req_type": r.req_type, "priority": r.priority, "description": r.description, "confirmed": r.confirmed}
        for r in rows
    ]


def _evaluation_text(db: Session, version_id: uuid.UUID) -> str | None:
    evaluation = latest_evaluation(db, version_id)
    if evaluation is None:
        return None
    dims = [(d.dimension, d.score, d.confidence) for d in evaluation.dimensions]
    risks = [r for r in ((evaluation.critique or {}).get("risks") or []) if isinstance(r, dict)]
    return generators.evaluation_block(evaluation.overall_score, dims, risks, evaluation.business_model)


def gather_references(db: Session, project: Project, structured: dict | None) -> list[dict]:
    """KB-B (technical) passages for the architect and the schema/API generators."""
    tech = ", ".join((structured or {}).get("technologies_mentioned") or [])
    queries = [
        f"{project.title} {project.category or ''} application architecture technology stack {tech}",
        "web application authentication authorization security best practices OWASP",
        "REST API design conventions pagination errors status codes",
        "PostgreSQL relational database schema design keys indexes",
    ]
    scope = Scope(user_id=project.user_id, project_id=project.id)
    seen: set[uuid.UUID] = set()
    refs: list[dict] = []
    try:
        # the four reference questions in one call (one embedding run)
        batches = search_many(db, queries, scope=scope, filters=Filters(kbs=["B"]), k=REFS_PER_QUERY)
    except Exception as exc:  # noqa: BLE001 - references are optional
        logger.warning("KB-B search failed (%s); continuing without references", exc)
        return refs
    for passages in batches:
        for p in passages:
            if p.chunk_id in seen or len(refs) >= MAX_REFERENCES:
                continue
            seen.add(p.chunk_id)
            refs.append({"id": f"R{len(refs) + 1}", "title": p.title, "url": p.url, "content": p.content})
    return refs


MAX_LOCAL_SOURCES = 10
LOCAL_RESULTS_PER_QUERY = 4


def local_support_queries(project: Project, structured: dict | None, startup: bool = True) -> list[str]:
    """Web searches for real help in the founder's place (incubators, grants, registration).

    ``startup``: incubators and coworking help this idea (``places/needs.py``)."""
    place = (project.location or "").strip()
    s = structured or {}
    field = (s.get("key_features") or [project.title])[0] if s else project.title
    where = f"in {place}" if place else ""
    return [
        *([f"startup incubators and accelerators {where}".strip()] if startup else []),
        f"government grants and funding programmes for startups {where}".strip(),
        f"how to register a company step by step {where}".strip(),
        f"business licence and permits for {project.title} {where}".strip(),
        f"startup competitions angel investor networks {where} {field}".strip(),
        f"pre-seed seed funding investors for startups {where}".strip(),
        f"small business loan microfinance {where}".strip(),
        *([f"affordable commercial space coworking rent small business {where}".strip()] if startup else []),
        # proof that the model works: real companies that grew from a similar idea
        f"successful startup case study {project.title} {field} {where}".strip(),
    ]


# a local-support source must talk about help for founders, not merely name the place
# ("Crows of Karachi" mentions Karachi and nothing a founder can use)
SUPPORT_TERMS = re.compile(
    r"incubat|accelerat|start-?up|grant|fund|invest|loan|microfinanc|cowork|co-work|competition|"
    r"entrepreneur|venture|seed|angel|licen[cs]|permit|regist|rent|lease|\bsmes?\b|small business|"
    r"case study|founded|founder|grew|scaled",
    re.IGNORECASE,
)


def is_support_source(title: str, text: str) -> bool:
    return bool(SUPPORT_TERMS.search(f"{title} {text}"))


def gather_local_support(db: Session, project: Project, structured: dict | None, startup: bool = True) -> list[dict]:
    """Live web-search results for the launch plan (RAG over the founder's place).

    Search failures never stop the blueprint: the plan then names no organisations.
    """
    try:
        provider = discovery.get_search_provider()
    except Exception as exc:  # noqa: BLE001 - search is optional
        logger.warning("no search provider for the launch plan (%s)", exc)
        return []
    seen: set[str] = set()
    out: list[dict] = []
    for query in local_support_queries(project, structured, startup):
        try:
            hits = provider.search(db, query, max_results=LOCAL_RESULTS_PER_QUERY, category="business")
        except Exception as exc:  # noqa: BLE001
            logger.warning("local support search failed for %r (%s)", query, exc)
            continue
        for hit in hits:
            if hit.url in seen or len(out) >= MAX_LOCAL_SOURCES:
                continue
            if not is_support_source(hit.title, hit.snippet or ""):
                continue
            seen.add(hit.url)
            out.append({"id": f"R{len(out) + 1}", "title": hit.title, "url": hit.url,
                        "content": (hit.snippet or "")[:900]})
    out += knowledge_support(db, project, structured, start=len(out) + 1, seen=seen, startup=startup)
    return out


MAX_PLACE_SOURCES = 6


def place_sources(places: list[dict], location: str, start: int) -> list[dict]:
    """OpenStreetMap places as LOCAL SUPPORT passages, so the plan can name and cite them."""
    out = []
    for p in places[:MAX_PLACE_SOURCES]:
        kind = "an incubator, accelerator or technology park" if p["kind"] == "incubator" \
            else "a coworking space or shared office"
        details = "; ".join(x for x in (f"address: {p['address']}" if p.get("address") else "",
                                         f"website: {p['website']}" if p.get("website") else "") if x)
        out.append({"id": f"R{start + len(out)}", "title": f"{p['name']} (OpenStreetMap)",
                    "url": p.get("website") or p["osm_url"],
                    "content": f"{p['name']} is {kind} in {location}, mapped in OpenStreetMap"
                               + (f" ({details})." if details else ".")})
    return out


KB_SUPPORT = 4


def knowledge_support(db: Session, project: Project, structured: dict | None, *, start: int,
                      seen: set[str], startup: bool = True) -> list[dict]:
    """RAG for the launch plan: focused passages from the knowledge bases (the project's research
    pages and uploads, KB-A business knowledge) about local support and successful startups."""
    place = (project.location or "").strip()
    profile = build_profile(project.title, structured, [], "")
    queries = [
        f"startup incubator accelerator grant funding programme {place}" if startup
        else f"small business grant loan funding programme {place}",
        f"successful startup case study {project.title} " + " ".join(profile.query_terms(4)),
    ]
    scope = Scope(user_id=project.user_id, project_id=project.id)
    out: list[dict] = []
    try:
        batches = search_many(db, queries, scope=scope, filters=Filters(kbs=["C", "A"]), k=KB_SUPPORT)
    except Exception as exc:  # noqa: BLE001 - knowledge is optional
        logger.warning("knowledge support search failed (%s)", exc)
        db.rollback()
        return out
    for passages in batches:
        for p in passages:
            key = p.url or str(p.chunk_id)
            if key in seen or len(out) >= KB_SUPPORT:
                continue
            seen.add(key)
            out.append({"id": f"R{start + len(out)}", "title": p.title, "url": p.url,
                        "content": focused_text(p.content, profile, 700)})
    return out


def premises_plan(db: Session, project: Project, version) -> PremisesPlan | None:
    """The place this idea needs and the one best-value property near its main area.

    None when it cannot be decided now: the plan then keeps its general advice on premises."""
    try:
        wanted = place_needs.needs_for(db, project, version)
    except Exception as exc:  # noqa: BLE001 - the plan is still a plan without it
        logger.warning("place needs failed (%s)", exc)
        db.rollback()
        return None
    plan = PremisesPlan(
        needs_space=wanted.needs_space, summary=wanted.summary, not_needed=wanted.not_needed,
        must_have=wanted.must_have, startup_places=bool(place_needs.STARTUP_KINDS & set(wanted.place_kinds)))
    if not wanted.needs_space or not project.location:
        return plan
    try:
        spots = areas.load(db, project)
        found = rentals.rentals(db, spots[0], wanted) if spots else None
    except Exception as exc:  # noqa: BLE001
        logger.warning("rent lookup failed (%s)", exc)
        db.rollback()
        return plan
    if found is None:
        return plan
    plan.status, plan.source = found.status, found.source
    best = next((x for x in found.listings if x.best_value), None)
    if best:
        plan.title, plan.url, plan.locality = best.title, best.url, best.locality
        plan.rent = f"{best.currency} {best.price:,}"
        plan.size = f"{best.area_sqm:,} m² ({round(best.area_sqm * 10.764):,} sq ft)" if best.area_sqm else ""
        plan.reason = best.reason[:1].upper() + best.reason[1:]
        plan.checked = found.checked_at.date().isoformat()
    return plan


# ------------------------------------------------------------------ run


_PLACES_POOL = None


def _places_pool():
    global _PLACES_POOL
    if _PLACES_POOL is None:
        from concurrent.futures import ThreadPoolExecutor

        _PLACES_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="places")
    return _PLACES_POOL


def support_places(db: Session, project_areas: list[GeoPlace], location: str) -> list[dict]:
    """Incubators and workspaces near the founder: the same ones as on the project's map.

    Falls back to a search by the name of the place when the map has no saved area or no answer."""
    if project_areas:
        try:
            found = ecosystem.places(db, project_areas[0], kinds=place_needs.STARTUP_KINDS).listings
        except Exception as exc:  # noqa: BLE001 - a plan without places is still a plan
            logger.warning("map places failed (%s)", exc)
            db.rollback()
            found = []
        if found:
            rows = [{"kind": "workspace" if x.category == "coworking" else "incubator", "name": x.name,
                     "address": x.address, "website": x.website,
                     "osm_url": next((p.url for p in x.proofs if p.source == "openstreetmap"), "" if x.website or not x.proofs
                                     else x.proofs[0].url)}
                    for x in found]
            return rows[:MAX_PLACE_SOURCES]
    return openweb.local_places(db, location)


def _places_in_own_session(project_areas: list[GeoPlace], location: str) -> list[dict]:
    from app.db.session import SessionLocal

    with SessionLocal() as session:
        places = support_places(session, project_areas, location)
        session.commit()  # keeps the search cache rows
        return places


def run_blueprint(
    db: Session,
    project_id: uuid.UUID,
    run_id: uuid.UUID | None = None,
    *,
    types: list[str] | None = None,
    instructions: str | None = None,
    provider=None,
) -> dict:
    project, version = _load(db, project_id)
    run = _start_run(db, run_id)
    started = time.monotonic()
    unknown = [t for t in (types or []) if t not in generators.ORDER]
    if unknown:
        raise ValueError(f"Unknown blueprint section(s): {unknown}")

    try:
        if version.structured_idea is None:
            _understand_first(db, project, version)
            project, version = _load(db, project_id)
            run = db.get(AgentRun, run_id) if run_id else None
            project.status = "analysing"
            db.commit()

        # decided after understanding, which sets the category when the user picked none
        # (business adds the launch plan)
        allowed = applicable_types(project.category)
        wanted = [t for t in generators.ORDER if t in (types or generators.ORDER) and t in allowed]
        if not wanted:
            raise ValueError(f"No blueprint section(s) {types} apply to a {project.category} project")

        notices: list[str] = []  # run-level, for the run summary
        evaluation = _evaluation_text(db, version.id)
        no_eval = "This version has not been evaluated, so the blueprint does not use scores or risks."
        no_refs = "No technical references (KB-B) were found; choices rest on general practice."
        if evaluation is None:
            notices.append(no_eval)
        refs = (
            gather_references(db, project, version.structured_idea)
            if set(wanted) & generators.USES_REFERENCES
            else []
        )
        if set(wanted) & generators.USES_REFERENCES and not refs:
            notices.append(no_refs)
        premises = premises_plan(db, project, version) if set(wanted) & generators.USES_LOCAL_SUPPORT else None
        startup = premises is None or premises.startup_places
        local = (
            gather_local_support(db, project, version.structured_idea, startup)
            if set(wanted) & generators.USES_LOCAL_SUPPORT
            else []
        )
        # OpenStreetMap places can take tens of seconds (Overpass): look them up on the side while
        # the sections before the launch plan are written, and wait for them only when it is next
        places_job = (
            _places_pool().submit(_places_in_own_session, areas.of(project), project.location)
            if set(wanted) & generators.USES_LOCAL_SUPPORT and project.location and startup and len(wanted) > 1
            else None
        )
        places = (
            support_places(db, areas.of(project), project.location)
            if set(wanted) & generators.USES_LOCAL_SUPPORT and project.location and startup and places_job is None
            else []
        )
        local += place_sources(places, project.location or "", start=len(local) + 1)
        if set(wanted) & generators.USES_LOCAL_SUPPORT and not project.location:
            notices.append("No location is known, so the launch plan is general. Add the city and "
                           "country to the project for local "
                           + ("incubators, grants and rules." if startup else "rents, grants and rules."))

        def section_notices(artifact_type: str) -> list[str]:
            """Only the notices that are true for this section's own inputs."""
            out = [no_eval] if no_eval in notices and artifact_type in generators.USES_EVALUATION else []
            if no_refs in notices and artifact_type in generators.USES_REFERENCES:
                out.append(no_refs)
            return out
        reqs = _requirements(db, version.id)
        ctx = Context(
            title=project.title,
            category=project.category,
            idea=generators.idea_block(project.title, project.category, version.idea_text,
                                       version.structured_idea, reqs),
            evaluation=evaluation,
            references=refs,
            requirements=[
                {"kind": "non_functional" if r["req_type"] == "non_functional" else "functional",
                 "priority": r["priority"] or "should", "text": r["description"]}
                for r in reqs if r["req_type"] in ("functional", "non_functional")
            ],
            location=project.location or "",
            local_support=local,
            local_search="ok" if local else "empty",
            local_places=places,
            place=premises,
        )

        usage = Usage()
        made: dict[str, int] = {}
        latest = latest_artifacts(db, version.id)
        for artifact_type in wanted:
            if artifact_type in generators.USES_LOCAL_SUPPORT and places_job is not None:
                try:
                    places = places_job.result(timeout=openweb.OVERPASS_BUDGET_SECONDS + 30)
                except Exception as exc:  # noqa: BLE001 - the plan is written without places
                    logger.info("places lookup failed: %s", exc)
                    places = []
                places_job = None
                ctx.local_places = places
                ctx.local_support = local + place_sources(places, project.location or "", start=len(local) + 1)
                ctx.local_search = "ok" if ctx.local_support else "empty"
            upstream = {t: _upstream(row) for t, row in latest.items()}
            section = generators.generate_section(
                provider or get_llm(),
                artifact_type,
                ctx,
                upstream,
                usage,
                instructions=instructions if len(wanted) == 1 else None,
            )
            row = ProjectArtifact(
                version_id=version.id,
                artifact_type=artifact_type,
                format="markdown",
                content=section.markdown,
                artifact_version=next_version_no(db, version.id, artifact_type),
                edited_by_user=False,
                run_id=run.id if run else None,
                instructions=(instructions or None) if len(wanted) == 1 else None,
                data={
                    **section.data,
                    "based_on": section.based_on,
                    "notices": section_notices(artifact_type),
                    "model": usage.model,
                    "prompt_version": PROMPT_VERSION,
                },
            )
            db.add(row)
            db.commit()  # each finished section is kept even if a later one fails
            latest[artifact_type] = row
            made[artifact_type] = row.artifact_version

        summary = {
            "version_no": version.version_no,
            "sections": made,
            "references": len(refs),
            "notices": notices,
            "llm_calls": usage.calls,
            "seconds": round(time.monotonic() - started, 1),
        }
        project.status = "ready"
        if run is not None:
            run.status = "succeeded"
            run.finished_at = _utcnow()
            run.model_name = usage.model
            run.prompt_version = PROMPT_VERSION
            run.tokens_in = usage.tokens_in
            run.tokens_out = usage.tokens_out
            run.output_ref = summary
        db.commit()
        return summary

    except Exception as exc:
        logger.exception("blueprint failed for %s", project_id)
        _fail_run(db, project, run_id, exc, "ready" if version.structured_idea else "failed")
        raise
