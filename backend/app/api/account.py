"""The signed-in user's own account: usage meter, data export and account deletion."""

from __future__ import annotations

import os
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.security import verify_password
from app.db.session import get_db
from app.models.platform import DataRequest
from app.models.user import User
from app.schemas.support import DataRequestOut, DeleteAccountIn
from app.services import accounts, audit, jobs
from app.services.platform_config import feature_enabled
from app.services.usage import limits_summary, usage_series

router = APIRouter(prefix="/account", tags=["account"])


@router.get("/usage")
def usage(days: int = Query(30, ge=1, le=90), db: Session = Depends(get_db),
          user: User = Depends(get_current_user)) -> dict:
    return {"limits": limits_summary(db, user), "days": usage_series(db, user.id, days)}


@router.get("/data-requests", response_model=list[DataRequestOut])
def data_requests(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> list[DataRequest]:
    return list(db.scalars(
        select(DataRequest).where(DataRequest.user_id == user.id).order_by(DataRequest.created_at.desc()).limit(10)
    ))


@router.post("/data-export", response_model=DataRequestOut, status_code=status.HTTP_202_ACCEPTED)
def request_export(request: Request, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)) -> DataRequest:
    if not feature_enabled(db, "data_export"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Data export is turned off. Contact support.")
    running = db.scalar(select(DataRequest).where(
        DataRequest.user_id == user.id, DataRequest.type == "export", DataRequest.status.in_(("pending", "processing"))
    ))
    if running is not None:
        return running
    req = accounts.request_export(db, user, "user")
    audit.record(db, actor_type="user", actor_id=user.id, action="user.data_export_requested",
                 target_type="user", target_id=user.id, request=request)
    db.commit()
    jobs.dispatch("export", req.id)
    return req


@router.get("/data-requests/{request_id}/download")
def download_export(request_id: uuid.UUID, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)) -> FileResponse:
    req = db.get(DataRequest, request_id)
    if req is None or req.user_id != user.id or req.type != "export":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Export not found.")
    if req.status != "completed" or not req.file_path or not os.path.exists(req.file_path):
        raise HTTPException(status.HTTP_409_CONFLICT, "This export is not ready or has expired.")
    return FileResponse(req.file_path, media_type="application/zip", filename="ideaform-data-export.zip")


@router.post("/delete", status_code=status.HTTP_202_ACCEPTED)
def delete_account(payload: DeleteAccountIn, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)) -> dict:
    if not feature_enabled(db, "self_service_delete"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Contact support to delete your account.")
    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "That password is not correct.")
    req = accounts.request_deletion(db, user, "user")
    audit.record(db, actor_type="user", actor_id=user.id, action="user.delete_requested", target_type="user",
                 target_id=user.id, after={"status": "pending_deletion"}, request=request)
    db.commit()
    return {"status": "pending_deletion", "purge_after": req.expires_at.isoformat()}
