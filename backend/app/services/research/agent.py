"""Research Agent v1 (AI_DESIGN 6.3).

1. Plan 4-8 queries from the structured idea (fast tier; template fallback).
2. Discover candidate URLs with IdeaForm's own scraper over official open APIs
   (``research.sources``; cached, stale cache and seeds as fallback).
3. Crawl permitted pages through the robots/rate-limit guard and store them as
   private project knowledge (KB-C) with provenance in ``scrape_jobs``/``crawl_pages``.
4. Retrieve evidence per query with hybrid search across KB-A/B/C.
5. List questions the evidence does not answer.
6. Turn what the evidence shows is missing into requirements (``findings``): added by
   IdeaForm for a non-technical project, suggested for the user to accept when technical.

Retrieval is requirement-driven (``knowledge.focus``): queries are planned from the
requirements, and only passages that serve them count as evidence.

Competitor extraction (step 4 of the design) belongs to Phase 3 task 3.4.
"""

from __future__ import annotations

import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.scrape import ScrapeJob
from app.services.knowledge.retrieval import Scope, keyword_terms, search
from app.services.knowledge.focus import build_profile, focused_text, is_relevant
from app.services.nlp.pipeline import _fail_run, _load, _start_run, requirement_dicts
from app.services.research.findings import suggest_requirements
from app.services.research.discovery import SearchHit, get_search_provider
from app.services.research.planner import ResearchQuery, place_words, plan_queries
from app.services.scrapers.crawler import CrawlTarget, Crawler

logger = logging.getLogger(__name__)

MIN_EVIDENCE = 2


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _interleave(per_query: list[list[SearchHit]], limit: int) -> list[SearchHit]:
    """Round-robin across queries so one query cannot use the whole page budget."""
    out, seen = [], set()
    depth = max((len(h) for h in per_query), default=0)
    for i in range(depth):
        for hits in per_query:
            if i < len(hits) and hits[i].url not in seen:
                seen.add(hits[i].url)
                out.append(hits[i])
                if len(out) >= limit:
                    return out
    return out


_SIDE_POOL: ThreadPoolExecutor | None = None


def _side_pool() -> ThreadPoolExecutor:
    global _SIDE_POOL
    if _SIDE_POOL is None:
        _SIDE_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="findings")
    return _SIDE_POOL


def _findings_in_own_session(project_id: uuid.UUID, version_id: uuid.UUID):
    """``suggest_requirements`` on its own session: (rows added, model call, findings used)."""
    from app.db.session import SessionLocal
    from app.models.project import Project, ProjectVersion

    with SessionLocal() as session:
        project = session.get(Project, project_id)
        version = session.get(ProjectVersion, version_id)
        rows, result, used = suggest_requirements(session, project, version)
        session.commit()
        return len(rows), result, used


def _facts_in_own_session(source_ids: list[uuid.UUID], project_brief: str, deadline: float):
    """Verified fact extraction on its own session (nlp.verified_extraction): its summary."""
    from app.db.session import SessionLocal
    from app.services.nlp.verified_extraction import extract_verified_facts

    with SessionLocal() as session:
        try:
            summary = extract_verified_facts(session, source_ids, project_brief=project_brief, deadline=deadline)
            session.commit()
            return summary
        except Exception:  # noqa: BLE001 - extraction never fails the research run
            session.rollback()
            logger.exception("verified extraction failed")
            return None


def run_research(
    db: Session,
    project_id: uuid.UUID,
    run_id: uuid.UUID | None = None,
    *,
    extra_queries: list[str] | None = None,
    extra_urls: list[str] | None = None,
    crawler_factory=None,
    provider=None,
    quick: bool = False,
) -> dict:
    """Research the project's current version and store what it finds as KB-C.

    ``quick``: the first-sources pass of a live analysis. It runs while the idea is still being
    understood, from the founder's own words: a few planned queries, a short time limit and a
    small page budget, no evidence summary and no requirement findings. Its pages land on the
    Research tab within a minute; the full research that follows skips what it already stored.
    """
    settings = get_settings()
    project, version = _load(db, project_id)
    status_on_failure = project.status if project.status in ("ready", "draft") else "ready"
    if quick:  # runs inside an analysis: never change the project's status
        status_on_failure = project.status
    run = _start_run(db, run_id)
    started = time.monotonic()
    marks: dict[str, int] = {}  # per-phase milliseconds, for the run summary and /runs/{id}
    last = [started]

    def mark(phase: str) -> None:
        now = time.monotonic()
        marks[phase] = int((now - last[0]) * 1000)
        last[0] = now

    try:
        structured = version.structured_idea or {}
        req_dicts = requirement_dicts(version)
        profile = build_profile(project.title, structured, req_dicts, version.idea_text)
        planned, plan_result = plan_queries(structured, version.idea_text, project.title, req_dicts,
                                            location=project.location)
        queries: list[ResearchQuery] = list(planned)
        for q in extra_queries or []:
            if q.strip():
                queries.insert(0, ResearchQuery(query=q.strip()[:300], intent="competitors"))
        queries = queries[: settings.research_max_queries + len(extra_queries or [])]
        if quick:
            queries = queries[: settings.research_quick_queries]
        mark("plan")

        provider = provider or get_search_provider()
        per_query: list[list[SearchHit]] = []
        query_log = []
        many = getattr(provider, "search_many", None)
        if callable(many) and len(queries) > 1:  # the queries' API calls run side by side
            found = many(db, [q.query for q in queries], max_results=settings.search_max_results,
                         category=project.category)
        else:
            found = [provider.search(db, q.query, max_results=settings.search_max_results,
                                     category=project.category) for q in queries]
        for q, hits in zip(queries, found):
            per_query.append(hits)
            query_log.append(
                {
                    "query": q.query,
                    "intent": q.intent,
                    "hits": len(hits),
                    "origin": hits[0].origin if hits else "none",
                }
            )
        db.commit()  # keep cache/usage rows even if crawling fails later
        mark("discover")

        # with a location, pages about that place come first within each query's results
        city, country = place_words(project.location)
        if country:
            # (not ``marks``: that name holds the phase timings, and rebinding it made every
            # research run with a location fail at the next timing mark)
            place_marks = [w.lower() for w in (city, country) if w]

            def local_first(hit: SearchHit) -> int:
                text = f"{hit.title} {hit.snippet} {hit.url}".lower()
                return 0 if any(m in text for m in place_marks) else 1

            per_query = [sorted(h, key=local_first) for h in per_query]
        hits = _interleave(per_query, settings.research_quick_pages if quick else settings.search_results_per_run)
        targets = [CrawlTarget(url=u.strip(), discovery_source="user") for u in (extra_urls or []) if u.strip()]
        targets += [
            CrawlTarget(url=h.url, discovery_source=h.origin, title_hint=h.title) for h in hits
        ]

        job = ScrapeJob(
            project_id=project.id,
            run_id=run.id if run else None,
            adapter="research_agent",
            seed_urls=[t.url for t in targets],
            status="running",
            started_at=_utcnow(),
        )
        db.add(job)
        db.flush()

        topic = " ".join(
            [project.title, structured.get("problem", "")]
            + list(structured.get("key_features") or [])
            + list(structured.get("target_users") or [])
        ) or version.idea_text
        crawler = (crawler_factory or Crawler)(
            db,
            job,
            kb="C",
            user_id=project.user_id,
            project_id=project.id,
            category=project.category,
            # pages must be about the idea AND its needs, not just share the topic word
            topic_terms=list(dict.fromkeys(keyword_terms(topic, limit=15) + profile.query_terms(10))),
            deadline=started + (settings.research_quick_seconds if quick else settings.research_max_seconds),
        )
        stats = crawler.crawl(targets)
        job.status = "succeeded"
        job.finished_at = _utcnow()
        db.commit()
        mark("crawl")

        # the requirement findings (retrieval + one model call) do not read the evidence below, so
        # they run on their own session while the evidence searches run here
        findings_job = None
        if version.structured_idea is not None and not quick:
            db.commit()  # the pages just stored must be visible to the other session
            findings_job = _side_pool().submit(_findings_in_own_session, project.id, version.id)
        # verified facts from the new pages become extra KB-C chunks (their own session, alongside)
        facts_job = None
        from app.services.nlp import verified_extraction

        if (settings.verified_extraction_enabled and not quick and stats.source_ids
                and verified_extraction.llm_available()):
            db.commit()
            facts_job = _side_pool().submit(
                _facts_in_own_session, list(stats.source_ids), topic[:600],
                started + settings.research_max_seconds,
            )

        scope = Scope(user_id=project.user_id, project_id=project.id)
        evidence = []
        unanswered = []
        for q in ([] if quick else queries):
            passages = [p for p in search(db, q.query, scope=scope, k=8) if is_relevant(p.content, profile)][:5]
            evidence.append(
                {
                    "query": q.query,
                    "passages": [
                        {"chunk_id": str(p.chunk_id), "source_id": str(p.source_id), "kb": p.kb,
                         "title": p.title, "url": p.url,
                         "excerpt": focused_text(p.content, profile, 300)}
                        for p in passages
                    ],
                }
            )
            if len(passages) < MIN_EVIDENCE:
                unanswered.append(q.query)
        mark("evidence")

        suggested, findings_result, findings_used = 0, None, 0
        if findings_job is not None:
            suggested, findings_result, findings_used = findings_job.result()
            db.expire(version, ["requirements"])  # requirement rows were added by the other session
        mark("findings")
        facts = facts_job.result() if facts_job is not None else None
        if facts_job is not None:
            mark("facts")

        summary = {
            "requirements_suggested": suggested,
            "requirements_added": suggested if project.expertise == "non_technical" else 0,
            "findings": findings_used,
            "queries": query_log,
            "pages_requested": stats.requested,
            "pages_fetched": stats.fetched,
            "pages_stored": stats.stored,
            "pages_skipped_robots": stats.skipped_robots,
            "pages_rejected": stats.rejected,
            "duplicates": stats.duplicates,
            "sources": len(stats.source_ids),
            "scrape_job_id": str(job.id),
            "unanswered_questions": unanswered,
            "evidence": evidence,
            "timings_ms": marks,
            "seconds": round(time.monotonic() - started, 1),
            "quick": quick,
            "verified_facts": facts.as_dict() if facts else None,
        }
        if not quick:
            project.status = "ready"
        if run is not None:
            run.status = "succeeded"
            run.finished_at = _utcnow()
            run.model_name = plan_result.model if plan_result else None
            calls = [plan_result, findings_result, *(facts.results if facts else [])]
            run.tokens_in = sum(r.tokens_in for r in calls if r)
            run.tokens_out = sum(r.tokens_out for r in calls if r)
            run.output_ref = summary
        db.commit()
        return summary

    except Exception as exc:
        logger.exception("research failed for %s", project_id)
        _fail_run(db, project, run_id, exc, status_on_failure)
        raise
