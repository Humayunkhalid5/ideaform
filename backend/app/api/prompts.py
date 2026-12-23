"""Improve prompt: complete a vague idea before a project is created from it.

Nothing is stored. The user reviews and edits the returned text in the new project page and
creates the project with it, or keeps their own words.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.rate_limit import SlidingWindowLimiter
from app.db.session import get_db
from app.models.user import User
from app.schemas.project import Category, Expertise
from app.services.llm.base import LLMError
from app.services.nlp import prompt_improver
from app.services.quota import daily_limit, tokens_used_today

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects", tags=["projects"])

# there is no project yet to book the tokens on, so the number of calls is capped instead
improve_limiter = SlidingWindowLimiter(20, 3600)


class ImprovePromptRequest(BaseModel):
    idea_text: str = Field(min_length=3, max_length=12_000)
    title: str = Field(default="", max_length=200)
    location: str = Field(default="", max_length=200)
    category: Category | None = None
    expertise: Expertise = "technical"


class PromptArea(BaseModel):
    key: str
    label: str
    stated: int  # details found in the user's own words
    assumed: int  # details IdeaForm added, marked "(assumption)" in the text


class PromptQuestionOut(BaseModel):
    area: str
    area_label: str
    question: str
    why: str = ""


class ImprovePromptOut(BaseModel):
    prompt: str
    areas: list[PromptArea]
    questions: list[PromptQuestionOut]


@router.post("/improve-prompt", response_model=ImprovePromptOut)
def improve_prompt(
    payload: ImprovePromptRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ImprovePromptOut:
    if len(payload.idea_text.strip()) < 3:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Write your idea first.")
    limit = daily_limit(current_user)
    if limit > 0 and tokens_used_today(db, current_user.id) >= limit:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            "Today's AI budget is used up. It resets at 00:00 UTC.")
    if improve_limiter.hit(str(current_user.id)) is not None:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            "That is a lot of improvements in one hour. Try again in a few minutes.")
    try:
        improved, _ = prompt_improver.improve_prompt(
            payload.idea_text.strip(),
            category=payload.category,
            expertise=payload.expertise,
            title=payload.title,
            location=payload.location,
        )
    except LLMError as exc:
        logger.warning("improve prompt failed: %s", exc)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "The prompt could not be improved right now. Your text is unchanged; "
                            "try again in a minute.") from exc
    return ImprovePromptOut(prompt=improved.prompt, areas=improved.areas, questions=improved.questions)
