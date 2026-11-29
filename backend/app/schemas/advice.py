"""Plan advisor: evidence-backed recommendations to change requirements and the idea.

LLM-facing models are lenient (the open models drift on casing and field names); the
advisor validates targets and evidence ids afterwards.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schemas.evaluation import Dimension, normalise_ids, optional_dimension

Kind = Literal["add_requirement", "update_requirement", "remove_requirement", "update_idea"]
KINDS = ("add_requirement", "update_requirement", "remove_requirement", "update_idea")


def _kind(value: object) -> object:
    if not isinstance(value, str):
        return value
    key = re.sub(r"[^a-z]+", "_", value.strip().lower()).strip("_")
    if key in KINDS:
        return key
    if "idea" in key or "scope" in key or "pivot" in key or "position" in key:
        return "update_idea"
    if any(w in key for w in ("remove", "delete", "drop")):
        return "remove_requirement"
    if any(w in key for w in ("update", "change", "edit", "rewrite", "modify", "refine")):
        return "update_requirement"
    if any(w in key for w in ("add", "new", "create")):
        return "add_requirement"
    return key


def _optional_choice(allowed: tuple[str, ...]):
    def check(value: object) -> object:
        if isinstance(value, str):
            key = re.sub(r"[^a-z]+", "_", value.strip().lower()).strip("_")
            return key if key in allowed else None
        return None

    return check


class Recommendation(BaseModel):
    kind: Kind
    title: str = Field(max_length=300)
    rationale: str = ""
    target: str | None = None  # R# of the requirement to change or remove
    req_type: Literal["functional", "non_functional", "constraint", "assumption"] | None = None
    priority: Literal["must", "should", "could"] | None = None
    text: str = ""  # the new requirement text, or the sentence(s) to put into the idea
    expected_effect: str = ""
    dimension_affected: Dimension | None = None
    evidence_ids: list[str] = Field(default_factory=list)

    _kind = field_validator("kind", mode="before")(_kind)
    _dim = field_validator("dimension_affected", mode="before")(optional_dimension)
    _ids = field_validator("evidence_ids", mode="before")(normalise_ids)
    _type = field_validator("req_type", mode="before")(
        _optional_choice(("functional", "non_functional", "constraint", "assumption"))
    )
    _prio = field_validator("priority", mode="before")(_optional_choice(("must", "should", "could")))

    @field_validator("target", mode="before")
    @classmethod
    def _target(cls, value: object) -> object:
        if value is None:
            return None
        found = re.search(r"R\d{1,3}", str(value), re.IGNORECASE)
        return found.group(0).upper() if found else None


class AdviceResult(BaseModel):
    summary: str = ""
    recommendations: list[Recommendation] = Field(default_factory=list, max_length=16)


class AdviceDecision(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    decision: Literal["accepted", "edited", "dismissed"]
    edited_text: str | None = Field(default=None, max_length=4_000)


class AdviceApplyRequest(BaseModel):
    decisions: list[AdviceDecision] = Field(min_length=1, max_length=40)
