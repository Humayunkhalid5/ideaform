"""Project assistant: the owner asks short questions about their own project.

On for every signed-in user unless ``ENABLE_PROJECT_ASSISTANT=false`` (then 404). A user can
only ask about a project they own (``get_owned_project``), and the daily AI token budget and
a per-hour question limit apply.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.projects import get_owned_project
from app.config import get_settings
from app.db.session import get_db
from app.models.project import Project
from app.models.user import User
from app.services import assistant
from app.services.llm.base import LLMError
from app.services.quota import daily_limit, tokens_used_today


def require_assistant_enabled() -> None:
    if not get_settings().enable_project_assistant:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")


router = APIRouter(prefix="/projects", tags=["assistant"],
                   dependencies=[Depends(require_assistant_enabled)])


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=2_000)


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=800)
    history: list[Turn] = Field(default_factory=list, max_length=12)


def _progress_out(progress: assistant.Progress) -> dict:
    return {**progress.as_dict(), "state": progress.state,
            "estimate": assistant.humanize_seconds(progress.remaining_seconds)}


@router.get("/{project_id}/assistant/progress")
def assistant_progress(project: Project = Depends(get_owned_project), db: Session = Depends(get_db)) -> dict:
    """Where the analysis stands and roughly how long the rest takes (no model call)."""
    return _progress_out(assistant.analysis_progress(db, project))


@router.post("/{project_id}/assistant")
def ask_assistant(
    payload: Question,
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    question = payload.question.strip()
    if not question:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Ask a question first.")
    limit = daily_limit(current_user)
    if limit > 0 and tokens_used_today(db, current_user.id) >= limit:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            "Today's AI budget is used up. It resets at 00:00 UTC.")
    if not assistant.allow_question(str(current_user.id)):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            "That is a lot of questions in one hour. Try again in a few minutes.")
    context, progress = assistant.build_context(db, project, question)
    try:
        reply = assistant.answer(context, question, [t.model_dump() for t in payload.history])
    except LLMError:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "The assistant cannot answer right now. Try again in a minute.")
    return {
        "answer": reply.text,
        "provider": reply.provider,
        "model": reply.model,
        "tokens": reply.tokens,
        "progress": _progress_out(progress),
    }
