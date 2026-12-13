"""The Evaluation Agent's LLM calls, free of database code so they can be tested alone.

One evaluation is four structured calls (each JSON-validated with one repair):

1. dimensions, in two batches of three (strong tier) so each request stays inside
   the free tier's per-request token budget (a batch is retried with the dimensions the
   model skipped);
2. critique: risks, Devil's Advocate, improvements, alternatives (strong tier);
3. competitors from the competition evidence (fast tier, like the Research Agent);
4. business model (strong tier).

Only the critique reads the scores. The two score batches, the competitors and the business
model read the idea and the evidence alone, so those four start together and the critique
starts as soon as both batches are back. Every call keeps its own prompt and evidence, so the
answers are the same as a serial run; only the waiting overlaps.

``draft=True`` is the quick preliminary evaluation a live analysis shows while research is
still running: the scores and the competitors on the fast tier, no critique and no business
model. The full evaluation replaces it as soon as the research is in.
"""

from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from app.config import get_settings
from app.models.evaluation import DIMENSIONS
from app.schemas.evaluation import (
    DIMENSION_LABELS,
    BusinessModelResult,
    CompetitorItem,
    CompetitorList,
    CritiqueResult,
    DimensionBatch,
    DimensionResult,
    RewrittenIdea,
)
from app.services.evaluation import prompts
from app.services.evaluation.evidence import EvidenceSet, format_block
from app.services.llm import ChatMessage, generate_json
from app.services.llm.base import LLMError, LLMProvider, LLMResult, LLMTier

BATCHES = (
    ("technical_feasibility", "market_opportunity", "competition"),
    ("business_model", "resource_requirements", "execution_complexity"),
)
EVAL_TEMPERATURE = 0.2
CREATIVE_TEMPERATURE = 0.5
REASONING = "low"


@dataclass
class Usage:
    tokens_in: int = 0
    tokens_out: int = 0
    calls: int = 0
    model: str | None = None
    # several calls of one evaluation may run at the same time
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def add(self, result: LLMResult) -> None:
        with self._lock:
            self.tokens_in += result.tokens_in
            self.tokens_out += result.tokens_out
            self.calls += 1
            # calls finish in any order: name the model that did the scoring (the strong one
            # when it was used), not whichever helper call happened to answer first
            if self.model is None or result.model == get_settings().llm_model_strong:
                self.model = result.model


@dataclass
class Baseline:
    """The previous evaluation the new one is compared against (improvement loop)."""

    version_no: int
    idea_text: str
    dimensions: dict[str, dict]  # dimension -> {score, confidence, explanation}


@dataclass
class EvaluationDraft:
    summary: str
    dimensions: list[DimensionResult]
    critique: CritiqueResult
    competitors: list[CompetitorItem]
    business_model: BusinessModelResult | None
    usage: Usage
    notices: list[str] = field(default_factory=list)


# bookkeeping keys of structured_idea that are not part of the idea itself
_NOT_IDEA = {"classification", "user_text", "auto_completed", "clarity", "requirement_suggestions"}


def idea_block(
    title: str, structured: dict | None, idea_text: str, requirements: list[str] | None = None
) -> str:
    """The idea as the agents see it: text, NLP structure and the current requirement set."""
    s = {k: v for k, v in (structured or {}).items() if v and k not in _NOT_IDEA}
    block = (
        f"PROJECT: {title}\nIDEA TEXT:\n{idea_text[:3200]}\n\n"
        f"STRUCTURED IDEA (JSON):\n{json.dumps(s, ensure_ascii=False)[:1800]}"
    )
    if requirements:
        listed = "\n".join(f"- {r}" for r in requirements)[:1800]
        block += f"\n\nCURRENT REQUIREMENTS (the specification so far):\n{listed}"
    return block


def _baseline_block(baseline: Baseline | None, dims: tuple[str, ...]) -> str:
    if baseline is None:
        return ""
    rows = []
    for d in dims:
        prev = baseline.dimensions.get(d)
        if prev:
            rows.append(
                f"- {d}: {prev['score']} ({prev['confidence']}) - {str(prev['explanation'])[:260]}"
            )
    return (
        f"\n\nPREVIOUS EVALUATION (idea version {baseline.version_no}):\n" + "\n".join(rows)
        + f"\nPREVIOUS IDEA TEXT:\n{baseline.idea_text[:1500]}"
    )


def _call(provider, system: str, user: str, schema, usage: Usage, *, tier, temperature, max_tokens):
    parsed, result = generate_json(
        provider,
        [ChatMessage.system(system), ChatMessage.user(user)],
        schema,
        tier=tier,
        temperature=temperature,
        max_tokens=max_tokens,
        reasoning_effort=REASONING,
    )
    usage.add(result)
    return parsed


def score_batch(
    provider: LLMProvider,
    idea: str,
    evidence: EvidenceSet,
    usage: Usage,
    batch: tuple[str, ...],
    baseline: Baseline | None = None,
    tier: LLMTier = LLMTier.STRONG,
) -> tuple[list[str], dict[str, DimensionResult]]:
    """Score one batch of dimensions (one follow-up call if the model skipped one)."""
    results: dict[str, DimensionResult] = {}
    summaries: list[str] = []
    wanted = list(batch)
    for _ in range(2):
        block = format_block(evidence.subset(wanted))
        parsed: DimensionBatch = _call(
            provider,
            prompts.dimensions_task(wanted, baseline is not None),
            f"{idea}\n\nEVIDENCE:\n{block}{_baseline_block(baseline, tuple(wanted))}",
            DimensionBatch,
            usage,
            tier=tier,
            temperature=EVAL_TEMPERATURE,
            max_tokens=3200,
        )
        if parsed.summary:
            summaries.append(parsed.summary.strip())
        for dim in parsed.dimensions:
            if dim.dimension in wanted and dim.dimension not in results:
                results[dim.dimension] = dim
        wanted = [d for d in wanted if d not in results]
        if not wanted:
            break
    if wanted:
        raise LLMError(f"Evaluation incomplete: no result for {', '.join(wanted)}")
    return summaries, results


def _join_batches(parts: list[tuple[list[str], dict[str, DimensionResult]]]) -> tuple[str, list[DimensionResult]]:
    """Batches in their fixed order: the summary is the last batch's, as in a serial run."""
    results: dict[str, DimensionResult] = {}
    summaries: list[str] = []
    for batch_summaries, batch_results in parts:
        summaries += batch_summaries
        for name, dim in batch_results.items():
            results.setdefault(name, dim)
    summary = summaries[-1] if summaries else ""
    return summary, [results[d] for d in DIMENSIONS]


def score_dimensions(
    provider: LLMProvider,
    idea: str,
    evidence: EvidenceSet,
    usage: Usage,
    baseline: Baseline | None = None,
    tier: LLMTier = LLMTier.STRONG,
) -> tuple[str, list[DimensionResult]]:
    """Both batches at the same time (they share nothing), joined in their fixed order."""
    with ThreadPoolExecutor(max_workers=len(BATCHES), thread_name_prefix="score") as pool:
        futures = [pool.submit(score_batch, provider, idea, evidence, usage, batch, baseline, tier)
                   for batch in BATCHES]
        parts = [f.result() for f in futures]
    return _join_batches(parts)


def critique(
    provider: LLMProvider,
    idea: str,
    dimensions: list[DimensionResult],
    evidence: EvidenceSet,
    usage: Usage,
) -> CritiqueResult:
    scores = "\n".join(
        f"- {d.dimension}: {d.score} ({d.confidence}) - {d.explanation[:200]}" for d in dimensions
    )
    weakest = sorted(dimensions, key=lambda d: d.score)[:3]
    block = format_block(
        evidence.subset(["risks", "execution_complexity", "competition", "market_opportunity"])
    )
    return _call(
        provider,
        prompts.CRITIQUE_TASK,
        f"{idea}\n\nDIMENSION SCORES:\n{scores}\nWEAKEST: "
        f"{', '.join(d.dimension for d in weakest)}\n\nEVIDENCE:\n{block}",
        CritiqueResult,
        usage,
        tier=LLMTier.STRONG,
        temperature=CREATIVE_TEMPERATURE,
        max_tokens=4000,
    )


def extract_competitors(
    provider: LLMProvider, idea: str, evidence: EvidenceSet, usage: Usage
) -> list[CompetitorItem]:
    items = evidence.subset(["competition", "market_opportunity", "business_model"])
    if not items:
        return []
    parsed: CompetitorList = _call(
        provider,
        prompts.COMPETITOR_TASK,
        f"{idea}\n\nEVIDENCE:\n{format_block(items, max_chars=600)}",
        CompetitorList,
        usage,
        tier=LLMTier.FAST,
        temperature=0.0,
        max_tokens=2400,
    )
    return parsed.competitors[:6]


def analyse_business(
    provider: LLMProvider, idea: str, evidence: EvidenceSet, usage: Usage
) -> BusinessModelResult:
    block = format_block(evidence.subset(["business_model", "market_opportunity"]))
    return _call(
        provider,
        prompts.BUSINESS_TASK,
        f"{idea}\n\nEVIDENCE:\n{block}",
        BusinessModelResult,
        usage,
        tier=LLMTier.STRONG,
        temperature=EVAL_TEMPERATURE,
        max_tokens=2200,
    )


def evaluate(
    provider: LLMProvider,
    *,
    title: str,
    structured: dict | None,
    idea_text: str,
    evidence: EvidenceSet,
    baseline: Baseline | None = None,
    requirements: list[str] | None = None,
    draft: bool = False,
) -> EvaluationDraft:
    """Run every call and return the raw draft; validation and storage happen later."""
    usage = Usage()
    idea = idea_block(title, structured, idea_text, requirements)
    notices: list[str] = []
    tier = LLMTier.FAST if draft else LLMTier.STRONG
    # The two score batches, the competitors and the business model need nothing from each
    # other, so they start together; the critique reads the scores, so it starts when both
    # batches are back. Each call keeps exactly its prompt and evidence.
    with ThreadPoolExecutor(max_workers=5, thread_name_prefix="evaluate") as pool:
        batch_futures = [pool.submit(score_batch, provider, idea, evidence, usage, batch, baseline, tier)
                         for batch in BATCHES]
        competitors_future = pool.submit(extract_competitors, provider, idea, evidence, usage)
        business_future = None if draft else pool.submit(analyse_business, provider, idea, evidence, usage)
        try:
            summary, dimensions = _join_batches([f.result() for f in batch_futures])
        except Exception:
            for future in (competitors_future, business_future):
                if future is not None:
                    future.cancel()
            raise
        if draft:
            crit = CritiqueResult()
        else:
            crit = critique(provider, idea, dimensions, evidence, usage)  # a failed critique fails it
        try:
            competitors = competitors_future.result()
        except LLMError as exc:
            competitors = []
            notices.append(f"Competitor extraction failed and was skipped ({str(exc)[:120]}).")
        business = None
        if business_future is not None:
            try:
                business = business_future.result()
            except LLMError as exc:
                notices.append(f"Business model analysis failed and was skipped ({str(exc)[:120]}).")

    weakest = min(dimensions, key=lambda d: d.score).dimension
    for item in crit.improvements:
        item.dimension_affected = item.dimension_affected or weakest
    return EvaluationDraft(
        summary=summary,
        dimensions=dimensions,
        critique=crit,
        competitors=competitors,
        business_model=business,
        usage=usage,
        notices=notices,
    )


def fallback_change_reason(previous: dict, dim: DimensionResult) -> str:
    """A stated reason when the model gave none (a score change without one is not allowed)."""
    delta = dim.score - int(previous["score"])
    label = DIMENSION_LABELS[dim.dimension]
    first = dim.explanation.split(". ")[0].strip().rstrip(".")
    if delta == 0:
        return f"{label} is unchanged; the assessment still rests on: {first}."
    direction = "rose" if delta > 0 else "fell"
    conf = (
        f" Confidence moved from {previous['confidence']} to {dim.confidence}."
        if previous.get("confidence") != dim.confidence
        else ""
    )
    return f"{label} {direction} by {abs(delta)} points. The new assessment: {first}.{conf}"


def rewrite_idea(
    provider: LLMProvider,
    *,
    title: str,
    idea_text: str,
    changes: list[dict],
    note: str | None,
    context: str = "",
) -> tuple[RewrittenIdea, LLMResult]:
    lines = [f"- {c.get('title', 'Change')}: {c.get('change') or c.get('title')}" for c in changes]
    if note and note.strip():
        lines.append(f"- The user's own change: {note.strip()}")
    parsed, result = generate_json(
        provider,
        [
            ChatMessage.system(prompts.REWRITE_TASK),
            ChatMessage.user(
                f"PROJECT: {title}\nCURRENT IDEA:\n{idea_text[:8000]}\n\n"
                "ACCEPTED CHANGES:\n" + "\n".join(lines)
                + (f"\n\n{context}" if context else "")
            ),
        ],
        RewrittenIdea,
        tier=LLMTier.STRONG,
        temperature=0.3,
        max_tokens=3200,
        reasoning_effort=REASONING,
    )
    return parsed, result
