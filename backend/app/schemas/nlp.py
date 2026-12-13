"""Schemas for structured LLM output (validated, repaired once on failure)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Category = Literal["business", "software", "technology"]


class IdeaClassification(BaseModel):
    category: Category
    confidence: Literal["low", "medium", "high"]
    rationale: str = Field(max_length=600)


class StructuredIdea(BaseModel):
    category: Category
    problem: str
    target_users: list[str] = Field(default_factory=list)
    key_features: list[str] = Field(default_factory=list)
    technologies_mentioned: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    # city/region and country the founder is based in or launches in, only when stated
    location: str | None = ""


class RequirementItem(BaseModel):
    req_type: Literal["functional", "non_functional", "constraint", "assumption"]
    description: str = Field(max_length=1_000)
    priority: Literal["must", "should", "could"] = "should"
    source: Literal["extracted", "ai_suggestion"] = "extracted"


class RequirementList(BaseModel):
    requirements: list[RequirementItem] = Field(default_factory=list, max_length=40)


class AnsweredQuestion(BaseModel):
    question: str = Field(max_length=400)
    answer: str = Field(max_length=1_200)


class AutoSpec(BaseModel):
    """The full specification IdeaForm writes for a non-technical user (no review step)."""

    title: str = Field(default="", max_length=120)
    brief: str = Field(min_length=20, max_length=12_000)
    answers: list[AnsweredQuestion] = Field(default_factory=list, max_length=12)
    decisions: list[str] = Field(default_factory=list, max_length=20)
    requirements: list[RequirementItem] = Field(default_factory=list, max_length=40)
    # the founder's place as stated (or as given in LOCATION); never invented
    location: str | None = ""
class SuggestedRequirement(RequirementItem):
    """A requirement proposed to close a gap the idea text leaves open."""

    source: Literal["extracted", "ai_suggestion"] = "ai_suggestion"
    addresses: str = Field(default="", max_length=400)  # the missing item it answers
    rationale: str = Field(default="", max_length=600)


class SuggestedRequirementList(BaseModel):
    suggestions: list[SuggestedRequirement] = Field(default_factory=list, max_length=12)


# ---------------------------------------------------------------- knowledge enrichment
# Query expansion -> hybrid retrieval -> local reranking -> verified extraction
# (services/nlp/enrichment.py). The model contract and the API answer share these models.


class QueryExpansion(BaseModel):
    """A dynamic prompt turned into several search angles plus a hypothetical document."""

    core_intent: str = Field(default="", max_length=600)  # what the user really asks for
    sub_queries: list[str] = Field(default_factory=list, max_length=8)
    hyde_passage: str = Field(default="", max_length=2_000)


class VerifiedReference(BaseModel):
    """One citation the extraction stage made: a ref id, an exact quote, and what it shows."""

    ref_id: str = Field(default="", max_length=12)
    quote: str = Field(default="", max_length=800)
    note: str = Field(default="", max_length=400)


class ExtractedInsight(BaseModel):
    insight: str = Field(min_length=3, max_length=600)
    ref_ids: list[str] = Field(default_factory=list, max_length=8)
    # "[R1]" markers, added by the code from the references that passed the checks
    citations: list[str] = Field(default_factory=list, max_length=8)
    requirement: str = Field(default="", max_length=400)  # the need it serves
    cross_domain: bool = False  # taken from an adjacent industry and mapped to this project


class ProjectImprovement(BaseModel):
    """An actionable change for the project, with the exact requirements it adds."""

    title: str = Field(default="", max_length=200)
    change: str = Field(min_length=3, max_length=800)
    ref_ids: list[str] = Field(default_factory=list, max_length=8)
    # "[R1]" markers, added by the code from the references that passed the checks
    citations: list[str] = Field(default_factory=list, max_length=8)
    dimension: str = Field(default="", max_length=80)
    requirements: list[str] = Field(default_factory=list, max_length=10)


class EnrichmentResult(BaseModel):
    """The strict, grounded extraction the strong model returns."""

    verified_references: list[VerifiedReference] = Field(default_factory=list, max_length=20)
    extracted_insights: list[ExtractedInsight] = Field(default_factory=list, max_length=12)
    project_improvements: list[ProjectImprovement] = Field(default_factory=list, max_length=10)
    missing_data: list[str] = Field(default_factory=list, max_length=12)


class EnrichmentReferenceOut(BaseModel):
    """A checked reference with its exact source metadata."""

    ref_id: str
    chunk_id: str
    kb: str
    title: str | None = None
    url: str | None = None
    section: str | None = None
    publisher: str | None = None
    published_at: str | None = None
    chunk_index: int = 0
    quote: str
    note: str = ""


class EnrichmentOut(BaseModel):
    prompt: str
    core_intent: str = ""
    sub_queries: list[str]
    hyde_passage: str
    verified_references: list[EnrichmentReferenceOut]
    extracted_insights: list[ExtractedInsight]
    project_improvements: list[ProjectImprovement]
    missing_data: list[str]
    dropped: list[str]  # citations the checks removed, with the reason
    retrieval: dict = Field(default_factory=dict)
    timings_ms: dict = Field(default_factory=dict)
    model: str | None = None


class EnrichmentRequest(BaseModel):
    """An optional prompt; without one the project's own idea and requirements are used."""

    prompt: str | None = Field(default=None, max_length=4_000)
