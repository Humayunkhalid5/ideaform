"""The admin team: admins, invites, roles and the permission catalogue."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.admin.api.auth import admin_out
from app.admin.core.deps import AdminContext, Page, audit_admin, paginate, permissions_of, require, require_reauth
from app.admin.schemas import AdminPatchIn, InviteIn, RoleIn, RolePatchIn
from app.admin.services import accounts
from app.db.seed_data import SUPER_ADMIN
from app.db.session import get_db
from app.models.admin import AdminInvite, AdminUser, AdminUserRole, Permission, Role, RolePermission
from app.services.email import send_email

router = APIRouter(tags=["admin team"])


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _role_perms(db: Session, role_ids: list[uuid.UUID]) -> set[str]:
    if not role_ids:
        return set()
    return set(db.scalars(
        select(Permission.key).join(RolePermission, RolePermission.permission_id == Permission.id)
        .where(RolePermission.role_id.in_(role_ids))
    ))


def _check_grantable(db: Session, ctx: AdminContext, role_ids: list[uuid.UUID]) -> list[Role]:
    roles = list(db.scalars(select(Role).where(Role.id.in_(role_ids))))
    if len(roles) != len(set(role_ids)):
        raise HTTPException(422, "Unknown role.")
    extra = _role_perms(db, role_ids) - ctx.permissions
    if extra:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            f"You cannot grant permissions you do not have ({sorted(extra)[0]}).")
    return roles


# ------------------------------------------------------------------ admins


@router.get("/admins")
def list_admins(page: Page = Depends(), db: Session = Depends(get_db),
                ctx: AdminContext = Depends(require("admins.manage"))) -> dict:
    query = select(AdminUser).order_by(AdminUser.created_at)
    return paginate(db, query, page, lambda row: admin_out(row[0]))


@router.get("/admins/invites")
def list_invites(db: Session = Depends(get_db), ctx: AdminContext = Depends(require("admins.manage"))) -> list[dict]:
    rows = db.scalars(select(AdminInvite).where(AdminInvite.accepted_at.is_(None), AdminInvite.revoked_at.is_(None))
                      .order_by(AdminInvite.created_at.desc()))
    return [{"id": str(i.id), "email": i.email, "expires_at": i.expires_at.isoformat(),
             "expired": i.expires_at <= _now(), "created_at": i.created_at.isoformat()} for i in rows]


@router.post("/admins/invite", status_code=status.HTTP_201_CREATED)
def invite_admin(payload: InviteIn, request: Request, db: Session = Depends(get_db),
                 ctx: AdminContext = Depends(require("admins.manage"))) -> dict:
    roles = _check_grantable(db, ctx, payload.role_ids)
    invite, token = accounts.create_invite(db, payload.email, payload.role_ids, ctx.id)
    link = accounts.invite_link(token)
    audit_admin(db, request, ctx, "admin.invited", "admin_invite", invite.id,
                after={"email": invite.email, "roles": [r.key for r in roles]})
    db.commit()
    sent = send_email(invite.email, "You are invited to the IdeaForm admin portal",
                      f"{ctx.admin.full_name or ctx.admin.email} invited you to the IdeaForm admin portal as "
                      f"{', '.join(r.name for r in roles)}.\n\nSet up your account (link valid for 48 hours):\n{link}\n")
    return {"id": str(invite.id), "email": invite.email, "invite_link": link, "emailed": sent,
            "expires_at": invite.expires_at.isoformat()}


@router.delete("/admins/invites/{invite_id}")
def revoke_invite(invite_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                  ctx: AdminContext = Depends(require("admins.manage"))) -> dict:
    invite = db.get(AdminInvite, invite_id)
    if invite is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invite not found.")
    invite.revoked_at = _now()
    audit_admin(db, request, ctx, "admin.invite_revoked", "admin_invite", invite_id, before={"email": invite.email})
    db.commit()
    return {"ok": True}


def _get_admin(db: Session, admin_id: uuid.UUID) -> AdminUser:
    admin = db.get(AdminUser, admin_id)
    if admin is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Admin not found.")
    return admin


@router.get("/admins/{admin_id}")
def get_admin(admin_id: uuid.UUID, db: Session = Depends(get_db),
              ctx: AdminContext = Depends(require("admins.manage"))) -> dict:
    admin = _get_admin(db, admin_id)
    return admin_out(admin, permissions_of(db, admin.id))


@router.patch("/admins/{admin_id}")
def patch_admin(admin_id: uuid.UUID, payload: AdminPatchIn, request: Request, db: Session = Depends(get_db),
                ctx: AdminContext = Depends(require("admins.manage"))) -> dict:
    admin = _get_admin(db, admin_id)
    before = admin_out(admin)
    if payload.role_ids is not None:
        if admin.id == ctx.id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot change your own roles.")
        require_reauth(ctx)  # role changes need a fresh second factor
        roles = _check_grantable(db, ctx, payload.role_ids)
        if SUPER_ADMIN in [r.key for r in admin.roles] and SUPER_ADMIN not in [r.key for r in roles]:
            if [a for a in accounts.active_super_admins(db) if a != admin.id] == []:
                raise HTTPException(status.HTTP_409_CONFLICT, "The last Super Admin cannot lose that role.")
        accounts.set_roles(db, admin, payload.role_ids, ctx.id)
        accounts.revoke_sessions(db, admin.id)  # new tokens carry the new roles
    if payload.status is not None and payload.status != admin.status:
        if admin.id == ctx.id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot disable your own account.")
        if payload.status == "disabled":
            if SUPER_ADMIN in [r.key for r in admin.roles] and [a for a in accounts.active_super_admins(db) if a != admin.id] == []:
                raise HTTPException(status.HTTP_409_CONFLICT, "The last Super Admin cannot be disabled.")
            accounts.revoke_sessions(db, admin.id)
        if admin.status == "invited":
            raise HTTPException(status.HTTP_409_CONFLICT, "This admin has not accepted the invitation yet.")
        admin.status = payload.status
    if payload.full_name is not None:
        admin.full_name = payload.full_name
    db.flush()
    db.refresh(admin)
    audit_admin(db, request, ctx, "admin.updated", "admin", admin.id, before=before, after=admin_out(admin))
    db.commit()
    return admin_out(admin, permissions_of(db, admin.id))


@router.post("/admins/{admin_id}/disable")
def disable_admin(admin_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                  ctx: AdminContext = Depends(require("admins.manage"))) -> dict:
    return patch_admin(admin_id, AdminPatchIn(status="disabled"), request, db, ctx)


@router.post("/admins/{admin_id}/revoke-sessions")
def revoke_admin_sessions(admin_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                          ctx: AdminContext = Depends(require("admins.manage"))) -> dict:
    admin = _get_admin(db, admin_id)
    count = accounts.revoke_sessions(db, admin.id)
    audit_admin(db, request, ctx, "admin.sessions_revoked", "admin", admin.id, after={"revoked": count})
    db.commit()
    return {"revoked": count}


# ------------------------------------------------------------------ roles and permissions


def role_out(db: Session, role: Role) -> dict:
    members = db.scalar(select(func.count()).select_from(AdminUserRole).where(AdminUserRole.role_id == role.id))
    return {"id": str(role.id), "key": role.key, "name": role.name, "description": role.description,
            "is_system": role.is_system, "editable": role.key != SUPER_ADMIN,
            "permissions": sorted(p.key for p in role.permissions), "members": int(members or 0)}


@router.get("/permissions")
def list_permissions(db: Session = Depends(get_db), ctx: AdminContext = Depends(require("roles.manage"))) -> list[dict]:
    return [{"key": p.key, "area": p.area, "description": p.description}
            for p in db.scalars(select(Permission).order_by(Permission.area, Permission.key))]


@router.get("/roles")
def list_roles(db: Session = Depends(get_db), ctx: AdminContext = Depends(require("admins.manage"))) -> list[dict]:
    return [role_out(db, r) for r in db.scalars(select(Role).order_by(Role.is_system.desc(), Role.name))]


def _permission_ids(db: Session, ctx: AdminContext, keys: list[str]) -> list[uuid.UUID]:
    rows = db.execute(select(Permission.id, Permission.key).where(Permission.key.in_(keys))).all()
    if len(rows) != len(set(keys)):
        raise HTTPException(422, "Unknown permission.")
    extra = set(keys) - ctx.permissions
    if extra:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"You cannot grant {sorted(extra)[0]}: you do not have it.")
    return [r.id for r in rows]


@router.post("/roles", status_code=status.HTTP_201_CREATED)
def create_role(payload: RoleIn, request: Request, db: Session = Depends(get_db),
                ctx: AdminContext = Depends(require("roles.manage"))) -> dict:
    if db.scalar(select(Role).where(Role.key == payload.key)):
        raise HTTPException(status.HTTP_409_CONFLICT, "A role with that key exists.")
    perm_ids = _permission_ids(db, ctx, payload.permissions)
    role = Role(key=payload.key, name=payload.name, description=payload.description, is_system=False)
    db.add(role)
    db.flush()
    for pid in perm_ids:
        db.add(RolePermission(role_id=role.id, permission_id=pid))
    db.flush()
    db.refresh(role)
    out = role_out(db, role)
    audit_admin(db, request, ctx, "role.created", "role", role.id, after=out)
    db.commit()
    return out


@router.patch("/roles/{role_id}")
def patch_role(role_id: uuid.UUID, payload: RolePatchIn, request: Request, db: Session = Depends(get_db),
               ctx: AdminContext = Depends(require("roles.manage"))) -> dict:
    require_reauth(ctx)
    role = db.get(Role, role_id)
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Role not found.")
    if role.key == SUPER_ADMIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "The Super Admin role cannot be edited.")
    if role.id in [r.id for r in ctx.admin.roles]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot edit a role you hold.")
    before = role_out(db, role)
    if payload.name is not None:
        role.name = payload.name
    if payload.description is not None:
        role.description = payload.description
    if payload.permissions is not None:
        perm_ids = _permission_ids(db, ctx, payload.permissions)
        db.query(RolePermission).filter(RolePermission.role_id == role.id).delete()
        for pid in perm_ids:
            db.add(RolePermission(role_id=role.id, permission_id=pid))
    db.flush()
    db.expire(role, ["permissions"])
    out = role_out(db, role)
    audit_admin(db, request, ctx, "role.updated", "role", role.id, before=before, after=out)
    db.commit()
    return out


@router.delete("/roles/{role_id}")
def delete_role(role_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                ctx: AdminContext = Depends(require("roles.manage"))) -> dict:
    require_reauth(ctx)
    role = db.get(Role, role_id)
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Role not found.")
    if role.is_system:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Built-in roles cannot be deleted.")
    before = role_out(db, role)
    if before["members"]:
        raise HTTPException(status.HTTP_409_CONFLICT, "Remove this role from its admins first.")
    db.delete(role)
    audit_admin(db, request, ctx, "role.deleted", "role", role_id, before=before)
    db.commit()
    return {"ok": True}
