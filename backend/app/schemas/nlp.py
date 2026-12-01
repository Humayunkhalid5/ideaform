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
