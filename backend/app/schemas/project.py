"""Project, version and requirement schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Category = Literal["business", "software", "technology"]
HelpLevel = Literal["evaluate", "research", "blueprint", "everything"]
ProjectStatus = Literal["draft", "analysing", "ready", "failed", "archived"]
ReqType = Literal["functional", "non_functional", "constraint", "assumption"]
Priority = Literal["must", "should", "could"]
Expertise = Literal["non_technical", "technical"]


class ProjectCreate(BaseModel):
    # optional for non-technical users: derived from the idea, then named by IdeaForm
    title: str | None = Field(default=None, min_length=3, max_length=200)
    idea_text: str = Field(min_length=20, max_length=20_000)
    category: Category | None = None
    help_level: HelpLevel = "everything"
    expertise: Expertise = "technical"
    # where the founder is based or will launch; found in the idea text when not given
    location: str | None = Field(default=None, max_length=200)


class ProjectUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=200)
    category: Category | None = None
    help_level: HelpLevel | None = None
    status: ProjectStatus | None = None
    expertise: Expertise | None = None
    location: str | None = Field(default=None, max_length=200)


class RequirementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    req_type: ReqType
    description: str
    priority: Priority | None = None
    source: str | None = None
    confirmed: bool = False
    # research suggestions: why, and the focused excerpts behind it
    rationale: str | None = None
    evidence: list[dict] | None = None


class RequirementPatch(BaseModel):
    id: uuid.UUID
    req_type: ReqType | None = None
    description: str | None = Field(default=None, min_length=3, max_length=2_000)
    priority: Priority | None = None
    confirmed: bool | None = None


class RequirementCreate(BaseModel):
    """A requirement the user writes, or a suggested one they add (``suggestion_id``)."""

    req_type: ReqType = "functional"
    description: str = Field(min_length=3, max_length=2_000)
    priority: Priority = "should"
    suggestion_id: str | None = Field(default=None, max_length=64)


class RequirementUpdateRequest(BaseModel):
    requirements: list[RequirementPatch] = Field(min_length=1, max_length=200)


class VersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    version_no: int
    idea_text: str
    structured_idea: dict | None = None
    change_summary: str | None = None
    created_at: datetime


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    category: Category
    help_level: HelpLevel
    status: ProjectStatus
    expertise: Expertise = "technical"
    location: str | None = None
    current_version_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime


class AnalysisState(BaseModel):
    """Where the automatic pipeline stands for the current version (drives auto-resume)."""

    evaluated: bool = False
    blueprint_missing: list[str] = Field(default_factory=list)
    complete: bool = False
    active_run_id: uuid.UUID | None = None
    last_run_id: uuid.UUID | None = None
    last_run_status: str | None = None
    last_run_stopped: str | None = None  # why the last run stopped early, if it did
    last_run_finished_at: datetime | None = None
    # the requirements changed after the last evaluation: the analysis updates itself
    stale: bool = False
    spec_changed_at: datetime | None = None
    # newest result written for this version (evaluation, blueprint section, research source):
    # moves forward as each step of a running analysis lands, so open pages refresh step by step
    progress_at: datetime | None = None


class ProjectDetail(ProjectOut):
    version: VersionOut | None = None
    requirements: list[RequirementOut] = Field(default_factory=list)
    analysis: AnalysisState = Field(default_factory=AnalysisState)


class VersionCreate(BaseModel):
    idea_text: str = Field(min_length=20, max_length=20_000)
    change_summary: str | None = Field(default=None, max_length=1_000)
    # carry the current version's requirements over (unconfirmed) instead of starting empty
    copy_requirements: bool = False


class VersionSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    version_no: int
    change_summary: str | None = None
    parent_version_id: uuid.UUID | None = None
    has_structure: bool = False
    is_current: bool = False
    created_at: datetime


class VersionDetail(VersionOut):
    parent_version_id: uuid.UUID | None = None
    is_current: bool = False
    requirements: list[RequirementOut] = Field(default_factory=list)
