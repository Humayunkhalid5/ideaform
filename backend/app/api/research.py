"""Research (Phase 2): run the Research Agent, list sources, upload documents, search.

Every endpoint is owner-only (others get 404) and every search applies the
isolation rule: public KB-A/B plus this project's own KB-C.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.projects import _dispatch, _version_or_409, current_version, get_owned_project
from app.config import get_settings
from app.core.rate_limit import limit_heavy
from app.db.session import get_db
from app.models.project import Project
from app.models.research import ResearchChunk, ResearchSource
from app.models.scrape import CrawlPage, ScrapeJob
from app.models.user import User
from app.schemas.research import (
    CoverageOut,
    CoverageRow,
    CrawlPageOut,
    DocumentUploadOut,
    InsightGroup,
    InsightItem,
    InsightsOut,
    KnowledgeStats,
    PassageOut,
    ResearchRequest,
    ScrapeJobOut,
    SearchRequest,
    SearchResponse,
    SourceDetail,
    SourceOut,
)
from app.services.knowledge import retrieval
from app.services.knowledge.focus import NeedProfile, build_profile, focus, is_authentic, terms_of
from app.schemas.nlp import EnrichmentOut, EnrichmentRequest
from app.services.nlp import enrichment
from app.services.nlp.pipeline import requirement_dicts
from app.services.knowledge.ingest import DocumentIn, ingest_document
from app.services.knowledge.loaders import UnsupportedDocument, load_file
from app.services.knowledge.vector_store import uses_pgvector
from app.services.quota import ensure_within_quota
from app.services.research.discovery import lookups_today
from app.services.research.sources import enabled_sources

router = APIRouter(tags=["research"])


def _profile(db: Session, project: Project) -> NeedProfile | None:
    version = current_version(db, project)
    if version is None:
        return None
    return build_profile(project.title, version.structured_idea, requirement_dicts(version), version.idea_text)


MAX_HIGHLIGHTS = 4
LEAD_CHUNKS = 3  # passages that say what a source is about (an article's lead section)


def _source_out(db: Session, source: ResearchSource, profile: NeedProfile | None = None) -> SourceOut:
    out = SourceOut.model_validate(source)
    chunks = db.scalars(
        select(ResearchChunk.content)
        .where(ResearchChunk.source_id == source.id)
        .order_by(ResearchChunk.chunk_index)
    ).all()
    out.chunk_count = len(chunks)
    first = chunks[0] if chunks else None
    out.preview = (first[:400] + "…") if first and len(first) > 400 else first
    if profile is not None and chunks:
        # the sentences of the whole document that serve the requirements, best first
        found = []
        for text in chunks:
            found += focus(text, profile, max_sentences=3, max_chars=600)
        unique = {}
        for e in found:  # a document that repeats itself must not repeat its highlights
            unique.setdefault(" ".join(e.text.lower().split()), e)
        found = sorted(unique.values(), key=lambda e: -e.score)
        out.highlights = [{"text": e.text, "need": e.need} for e in found[:MAX_HIGHLIGHTS]]
        out.needs = list(dict.fromkeys(e.need for e in found[:MAX_HIGHLIGHTS] if e.need))
        out.relevance = round(sum(e.score for e in found[:MAX_HIGHLIGHTS]), 1)
        # related = authentic for THIS project (focus.is_authentic), judged on what the document is
        # about: its title and opening passages. A long article (a biography, an airline) mentions
        # nearly every word somewhere, so judging the whole text marked unrelated pages related.
        lead = " ".join([source.title or "", *chunks[:LEAD_CHUNKS]])
        out.relevant = bool(found) and is_authentic(lead, profile, source.kb, source.source_type)
    return out


def _passage_out(p: retrieval.Passage) -> PassageOut:
    return PassageOut(
        chunk_id=p.chunk_id, source_id=p.source_id, kb=p.kb, chunk_index=p.chunk_index,
        content=p.content, title=p.title, url=p.url, publisher=p.publisher,
        source_type=p.source_type, published_at=p.published_at, retrieved_at=p.retrieved_at,
        licence_note=p.licence_note, score=p.score, ranks=p.ranks,
    )


def _owned_source(db: Session, project: Project, source_id: uuid.UUID) -> ResearchSource:
    source = db.get(ResearchSource, source_id)
    if source is None or source.kb != "C" or source.project_id != project.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Source not found.")
    return source


@router.post("/projects/{project_id}/research", status_code=status.HTTP_202_ACCEPTED)
def start_research(
    payload: ResearchRequest | None = None,
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    """Run the Research Agent: plan queries, discover with the open-web scraper, crawl into KB-C."""
    payload = payload or ResearchRequest()
    version = _version_or_409(db, project)
    ensure_within_quota(db, current_user)
    options = {}
    if payload.queries:
        options["extra_queries"] = [q for q in payload.queries if q.strip()]
    if payload.urls:
        options["extra_urls"] = [str(u) for u in payload.urls]
    return _dispatch(db, project, version, "research", "research_project", options)


@router.get("/projects/{project_id}/sources", response_model=list[SourceOut])
def list_sources(
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
    source_type: str | None = Query(default=None),
) -> list[SourceOut]:
    """The project's private sources (KB-C): research pages and uploads."""
    stmt = select(ResearchSource).where(
        ResearchSource.kb == "C", ResearchSource.project_id == project.id
    )
    if source_type:
        stmt = stmt.where(ResearchSource.source_type == source_type)
    rows = db.scalars(stmt.order_by(ResearchSource.retrieved_at.desc())).all()
    profile = _profile(db, project)
    out = [_source_out(db, s, profile) for s in rows]
    # most useful for the requirements first; unrelated sources sink to the bottom
    return sorted(out, key=lambda s: (not s.relevant, -s.relevance))


@router.get("/projects/{project_id}/sources/{source_id}", response_model=SourceDetail)
def read_source(
    source_id: uuid.UUID,
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
) -> SourceDetail:
    source = _owned_source(db, project, source_id)
    detail = SourceDetail(**_source_out(db, source, _profile(db, project)).model_dump())
    chunks = db.scalars(
        select(ResearchChunk)
        .where(ResearchChunk.source_id == source.id)
        .order_by(ResearchChunk.chunk_index)
    ).all()
    detail.passages = [
        PassageOut(
            chunk_id=c.id, source_id=source.id, kb=c.kb, chunk_index=c.chunk_index,
            content=c.content, title=source.title, url=source.url, publisher=source.publisher,
            source_type=source.source_type, published_at=source.published_at,
            retrieved_at=source.retrieved_at, licence_note=source.licence_note,
        )
        for c in chunks
    ]
    return detail


@router.delete(
    "/projects/{project_id}/sources/{source_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
def delete_source(
    source_id: uuid.UUID,
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
) -> None:
    db.delete(_owned_source(db, project, source_id))  # chunks and embeddings cascade
    db.commit()


@router.post(
    "/projects/{project_id}/documents",
    response_model=DocumentUploadOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit_heavy)],
)
async def upload_document(
    file: UploadFile = File(...),
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DocumentUploadOut:
    """Upload a PDF, DOCX, TXT or MD file into this project's private KB-C."""
    limit = get_settings().max_upload_bytes
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(
            413, f"File is larger than {limit // 1_000_000} MB."
        )
    if not data:
        raise HTTPException(422, "The file is empty.")
    filename = file.filename or "upload.txt"
    try:
        loaded = load_file(data, filename)
    except UnsupportedDocument as exc:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(exc)) from exc

    result = ingest_document(
        db,
        DocumentIn(
            title=loaded.title,
            text=loaded.text,
            kb="C",
            url=None,
            source_type="upload",
            publisher=current_user.full_name or current_user.email,
            licence_note="Private upload: visible only to this project",
            attribution=f"Uploaded by the project owner ({filename})",
            category=project.category,
            adapter="upload",
            user_id=current_user.id,
            project_id=project.id,
        ),
        min_words=5,
    )
    if result.status == "rejected":
        db.rollback()
        raise HTTPException(422, f"Not ingested: {result.reason}")
    db.commit()
    source = db.get(ResearchSource, result.source_id)
    return DocumentUploadOut(status=result.status, source=_source_out(db, source))


@router.post("/projects/{project_id}/search", response_model=SearchResponse, dependencies=[Depends(limit_heavy)])
def search_knowledge(
    payload: SearchRequest,
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SearchResponse:
    """Hybrid retrieval over KB-A/B and this project's KB-C (the internal retrieval service)."""
    passages = retrieval.search(
        db,
        payload.query,
        scope=retrieval.Scope(user_id=current_user.id, project_id=project.id),
        filters=retrieval.Filters(
            kbs=payload.kbs,
            categories=payload.categories,
            source_types=payload.source_types,
            published_after=payload.published_after,
        ),
        mode=payload.mode,
        rerank=payload.rerank,
        k=payload.k,
    )
    return SearchResponse(
        query=payload.query,
        mode=payload.mode,
        passages=[_passage_out(p) for p in passages],
        evidence_block=retrieval.format_evidence(passages),
    )


@router.post("/projects/{project_id}/enrichment", response_model=EnrichmentOut,
             dependencies=[Depends(limit_heavy)])
def project_enrichment(
    payload: EnrichmentRequest | None = None,
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
) -> EnrichmentOut:
    """Verified references, insights and concrete improvements for this project.

    The prompt (or, without one, the project's own idea and requirements) is widened into five
    search angles and a hypothetical passage, retrieved with the existing hybrid search,
    reranked by the local cross-encoder, and extracted with exact quotes only. A citation that
    is not a retrieved passage, or a quote that is not in that passage, is dropped and listed
    in ``dropped``; what the evidence cannot answer is listed in ``missing_data``.
    """
    version = current_version(db, project)
    if version is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This project has no idea version yet.")
    result = enrichment.enrich(db, project, version, prompt=payload.prompt if payload else None)
    return EnrichmentOut(**result)


@router.get("/projects/{project_id}/enrichment", response_model=EnrichmentOut | None)
def latest_enrichment(
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
) -> EnrichmentOut | None:
    """The source insights the last analysis worked out (``null`` before the first one)."""
    from app.models.agent import AgentRun

    row = db.scalar(
        select(AgentRun).where(AgentRun.project_id == project.id, AgentRun.agent_name == "knowledge_insights",
                               AgentRun.status == "succeeded")
        .order_by(AgentRun.finished_at.desc().nulls_last()).limit(1)
    )
    if row is None or not isinstance(row.output_ref, dict):
        return None
    try:
        return EnrichmentOut(**row.output_ref)
    except ValueError:  # an older shape: nothing to show rather than an error
        return None


@router.get("/projects/{project_id}/crawl", response_model=list[ScrapeJobOut])
def list_crawl_jobs(
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
    limit: int = Query(default=5, ge=1, le=50),
) -> list[ScrapeJobOut]:
    """Provenance: recent scrape jobs with every URL's robots decision and status."""
    jobs = db.scalars(
        select(ScrapeJob)
        .where(ScrapeJob.project_id == project.id)
        .order_by(ScrapeJob.created_at.desc())
        .limit(limit)
    ).all()
    out = []
    for job in jobs:
        item = ScrapeJobOut.model_validate(job)
        item.pages = [
            CrawlPageOut.model_validate(p)
            for p in db.scalars(
                select(CrawlPage).where(CrawlPage.job_id == job.id).order_by(CrawlPage.fetched_at)
            )
        ]
        out.append(item)
    return out


@router.get("/knowledge/stats", response_model=KnowledgeStats)
def knowledge_stats(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
) -> KnowledgeStats:
    """Size of the shared knowledge bases (KB-C counted for the caller only)."""
    def count(model, kb: str) -> int:
        stmt = select(func.count()).select_from(model).where(model.kb == kb)
        if kb == "C":
            stmt = stmt.where(model.user_id == current_user.id)
        return db.scalar(stmt) or 0

    column = "vector(384)" if uses_pgvector(db) else "real[] (pgvector not installed)"
    return KnowledgeStats(
        kb={kb: count(ResearchSource, kb) for kb in "ABC"},
        chunks={kb: count(ResearchChunk, kb) for kb in "ABC"},
        embedding_column=column,
        web_lookups_today=lookups_today(db),
        web_sources=enabled_sources(),
    )


# ------------------------------------------------------------------ insights for the requirements

INSIGHT_NEEDS = 8
INSIGHTS_PER_NEED = 3


@router.get("/projects/{project_id}/insights", response_model=InsightsOut, dependencies=[Depends(limit_heavy)])
def project_insights(
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
) -> InsightsOut:
    """What the WHOLE knowledge (shared KB-A/KB-B and this project's KB-C) says about the
    project's requirements. Only authentic, project-related excerpts are returned
    (``focus.is_authentic``), cut down to the sentences that serve a requirement, grouped by it.
    No model call: retrieval and focusing only."""
    out = InsightsOut()
    out.knowledge_size = {
        kb: int(n) for kb, n in db.execute(
            select(ResearchChunk.kb, func.count()).group_by(ResearchChunk.kb)
        ).all()
    }
    version = current_version(db, project)
    if version is None:
        return out
    profile = build_profile(project.title, version.structured_idea, requirement_dicts(version), version.idea_text)
    scope = retrieval.Scope(user_id=project.user_id, project_id=project.id)
    seen: set[str] = set()
    groups: dict[str, list[InsightItem]] = {}
    needs = profile.top_needs(INSIGHT_NEEDS)
    queries = [" ".join(profile.words(profile.topic[:2] + need.terms[:6])) for need in needs]
    try:
        # one call embeds every requirement query at once; no cross-encoder here (is_authentic
        # and focus give the precision), so the page is quick
        found = retrieval.search_many(db, queries, scope=scope, k=8, rerank=False)
    except Exception:  # noqa: BLE001 - an empty or unavailable index shows nothing
        db.rollback()
        found = [[] for _ in queries]
    for need, passages in zip(needs, found):
        for p in passages:
            if not is_authentic(p.content, profile, p.kb, p.source_type):
                continue
            for e in focus(p.content, profile, max_sentences=2, max_chars=600):
                key = " ".join(e.text.lower().split())
                label = e.need or need.label
                if key in seen or len(groups.get(label, [])) >= INSIGHTS_PER_NEED:
                    continue
                seen.add(key)
                groups.setdefault(label, []).append(
                    InsightItem(text=e.text, title=p.title, url=p.url, kb=p.kb, source_type=p.source_type)
                )
    out.groups = [InsightGroup(need=label, items=items) for label, items in groups.items()]
    for items in groups.values():
        for item in items:
            out.by_kb[item.kb] = out.by_kb.get(item.kb, 0) + 1
    return out


# ------------------------------------------------------------------ coverage of the requirements


COVERAGE_MAX = 12
PRIORITY_ORDER = {"must": 0, "should": 1, "could": 2}


@router.get("/projects/{project_id}/coverage", response_model=CoverageOut, dependencies=[Depends(limit_heavy)])
def requirement_coverage(
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
) -> CoverageOut:
    """For the project's most important requirements (must first, at most ``COVERAGE_MAX``),
    search the knowledge and report whether any authentic excerpt supports each one. A
    requirement with nothing behind it is a gap the research has not closed. No model call."""
    version = current_version(db, project)
    if version is None:
        return CoverageOut()
    reqs = requirement_dicts(version)
    profile = build_profile(project.title, version.structured_idea, reqs, version.idea_text)
    scope = retrieval.Scope(user_id=project.user_id, project_id=project.id)
    ranked = sorted(reqs, key=lambda r: PRIORITY_ORDER.get(r.get("priority") or "should", 1))
    out = CoverageOut(total=len(reqs))
    checked = ranked[:COVERAGE_MAX]
    # same rule as the evidence view: search once per requirement, focus every authentic
    # passage, and file each excerpt under the requirement it serves best (whichever
    # search found it). A requirement with nothing filed under it has no evidence yet.
    found: dict[str, InsightItem] = {}
    queries = [
        " ".join(profile.words(profile.topic[:2] + terms_of(req.get("description") or "")[:6]))
        for req in checked
    ]
    try:
        # every requirement query in one call: the embedder runs once for all of them
        batches = retrieval.search_many(db, queries, scope=scope, k=8, rerank=False)
    except Exception:  # noqa: BLE001 - an empty or unavailable index: report what was checked
        db.rollback()
        batches = []
    searched = len(batches)
    for req, passages in zip(checked, batches):
        description = req.get("description") or ""
        for p in passages:
            if not is_authentic(p.content, profile, p.kb, p.source_type):
                continue
            for e in focus(p.content, profile, max_sentences=2, max_chars=400):
                label = e.need or description
                found.setdefault(label, InsightItem(text=e.text, title=p.title, url=p.url, kb=p.kb,
                                                    source_type=p.source_type))
    for req in checked[:searched]:
        description = req.get("description") or ""
        excerpt = found.get(description)
        out.rows.append(CoverageRow(description=description, priority=req.get("priority"),
                                    covered=excerpt is not None, excerpt=excerpt))
    out.checked = searched
    return out
