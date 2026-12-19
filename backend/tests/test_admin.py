"""Admin portal: sign-in with 2FA (and with password only when it is off), lockout, token separation, RBAC matrix, audit, support,
suspension, plans and usage."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.admin.core import rate_limit as admin_rate_limit
from app.admin.core import security as admin_security
from app.admin.core.deps import ACCESS_COOKIE, CSRF_COOKIE
from app.admin.services.accounts import create_invite, issue_cookies, set_roles
from app.admin_main import app as admin_app
from app.db.seed_data import ROLES
from app.db.session import get_db
from app.models.admin import AdminSession, AdminUser, Role
from app.models.agent import AgentRun
from app.models.audit import AuditLog
from app.models.billing import Plan, UsageDaily
from app.models.project import Project
from app.models.user import User
from tests.conftest import register_and_login

PASSWORD = "Tangerine-Orbit-42x"
NIL = "00000000-0000-0000-0000-000000000001"


@pytest.fixture
def admin_client(engine, db_session, monkeypatch):
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def _get_db():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    # exports run synchronously in tests (no background thread on the shared test database)
    from app.services import jobs

    monkeypatch.setattr(jobs, "dispatch", lambda name, *args, **kw: None)
    admin_app.dependency_overrides[get_db] = _get_db
    admin_rate_limit.reset()
    with TestClient(admin_app) as c:
        yield c
    admin_app.dependency_overrides.clear()
    admin_rate_limit.reset()


def make_admin(db, email: str, role_key: str) -> tuple[AdminUser, str]:
    secret = admin_security.new_totp_secret()
    admin = AdminUser(email=email, full_name=email.split("@")[0], status="active",
                      password_hash=admin_security.hash_password(PASSWORD),
                      totp_secret=admin_security.encrypt_secret(secret), totp_enabled=True)
    db.add(admin)
    db.flush()
    role = db.scalar(select(Role).where(Role.key == role_key))
    set_roles(db, admin, [role.id], None)
    db.commit()
    return admin, secret


def sign_in_directly(client: TestClient, db, admin: AdminUser) -> None:
    """A session as if password + TOTP had just been given (fresh re-auth)."""
    from fastapi import Response

    now = datetime.now(timezone.utc)
    session = AdminSession(admin_id=admin.id, refresh_token_hash=admin_security.token_hash(uuid.uuid4().hex),
                           reauth_at=now, expires_at=now + timedelta(hours=12))
    db.add(session)
    db.commit()
    db.refresh(admin)
    response = Response()
    csrf = issue_cookies(response, admin, session, None)
    client.cookies.set(ACCESS_COOKIE, admin_security.create_admin_token(admin.id, session.id, []))
    client.cookies.set(CSRF_COOKIE, csrf)
    client.headers["X-CSRF-Token"] = csrf


def as_role(client, db, role_key: str) -> AdminUser:
    admin, _ = make_admin(db, f"{role_key}-{uuid.uuid4().hex[:6]}@example.com", role_key)
    sign_in_directly(client, db, admin)
    return admin


def audit_count(db) -> int:
    db.expire_all()
    return db.scalar(select(func.count()).select_from(AuditLog))


# ------------------------------------------------------------------ sign-in


def test_invite_enrol_and_two_step_login(admin_client, db_session):
    role = db_session.scalar(select(Role).where(Role.key == "support_agent"))
    _, token = create_invite(db_session, "agent@example.com", [role.id], None)
    db_session.commit()

    assert admin_client.get(f"/admin/v1/auth/invite/{token}").json()["email"] == "agent@example.com"
    enrol = admin_client.post("/admin/v1/auth/totp/enroll", json={"token": token}).json()
    assert enrol["qr_svg"].startswith("<?xml") or "<svg" in enrol["qr_svg"]
    totp = pyotp.TOTP(enrol["secret"])

    weak = admin_client.post("/admin/v1/auth/invite/accept",
                             json={"token": token, "full_name": "Agent", "password": "password1234", "code": totp.now()})
    assert weak.status_code == 422
    accepted = admin_client.post("/admin/v1/auth/invite/accept",
                                 json={"token": token, "full_name": "Agent", "password": PASSWORD, "code": totp.now()})
    assert accepted.status_code == 200, accepted.text
    codes = accepted.json()["recovery_codes"]
    assert len(codes) == 10
    # the invite is spent
    assert admin_client.post("/admin/v1/auth/totp/enroll", json={"token": token}).status_code == 404

    stored = db_session.scalar(select(AdminUser).where(AdminUser.email == "agent@example.com"))
    assert enrol["secret"] not in (stored.totp_secret or "")  # encrypted at rest

    r = admin_client.post("/admin/v1/auth/login", json={"email": "agent@example.com", "password": PASSWORD})
    assert r.json() == {"step": "2fa"}
    assert admin_client.get("/admin/v1/auth/me").status_code == 401  # password alone is not a session
    r = admin_client.post("/admin/v1/auth/2fa", json={"code": totp.now()})
    assert r.status_code == 200, r.text
    me = admin_client.get("/admin/v1/auth/me").json()["admin"]
    assert "tickets.reply" in me["permissions"] and "users.delete" not in me["permissions"]

    # state-changing requests need the CSRF header
    assert admin_client.post("/admin/v1/auth/logout").status_code == 403
    admin_client.headers["X-CSRF-Token"] = admin_client.cookies.get(CSRF_COOKIE)
    assert admin_client.post("/admin/v1/auth/refresh").status_code == 200
    assert admin_client.post("/admin/v1/auth/logout").status_code == 200
    assert admin_client.get("/admin/v1/auth/me").status_code == 401

    # a recovery code works once
    admin_client.post("/admin/v1/auth/login", json={"email": "agent@example.com", "password": PASSWORD})
    assert admin_client.post("/admin/v1/auth/2fa", json={"recovery_code": codes[0]}).status_code == 200
    admin_client.post("/admin/v1/auth/login", json={"email": "agent@example.com", "password": PASSWORD})
    assert admin_client.post("/admin/v1/auth/2fa", json={"recovery_code": codes[0]}).status_code == 401


@pytest.fixture
def two_step_off(monkeypatch):
    """ADMIN_REQUIRE_2FA=false: email and password only."""
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "admin_require_2fa", False)


def test_2fa_setting_defaults_by_environment():
    from app.config import Settings

    assert Settings(environment="production", admin_require_2fa=None).admin_2fa_required is True
    assert Settings(environment="development", admin_require_2fa=None).admin_2fa_required is False
    assert Settings(environment="production", admin_require_2fa=False).admin_2fa_required is False


def test_password_only_login_when_2fa_is_off(admin_client, db_session, two_step_off):
    make_admin(db_session, "plain@example.com", "support_agent")
    assert admin_client.get("/admin/v1/auth/config").json() == {"require_2fa": False}
    wrong = admin_client.post("/admin/v1/auth/login", json={"email": "plain@example.com", "password": "nope-nope-nope"})
    assert wrong.status_code == 401
    r = admin_client.post("/admin/v1/auth/login", json={"email": "Plain@Example.com", "password": PASSWORD})
    assert r.status_code == 200, r.text
    assert r.json()["step"] == "done" and r.json()["csrf_token"]
    me = admin_client.get("/admin/v1/auth/me").json()
    assert me["require_2fa"] is False and me["admin"]["email"] == "plain@example.com"
    actions = db_session.scalars(select(AuditLog.after).where(AuditLog.action == "admin.login")).all()
    assert {"method": "password"}.items() <= actions[-1].items()


def test_password_login_still_locks_out_when_2fa_is_off(admin_client, db_session, two_step_off):
    make_admin(db_session, "lock2@example.com", "support_agent")
    for _ in range(5):
        admin_client.post("/admin/v1/auth/login", json={"email": "lock2@example.com", "password": "wrong-password-1"})
    r = admin_client.post("/admin/v1/auth/login", json={"email": "lock2@example.com", "password": PASSWORD})
    assert r.status_code == 423


def test_reauth_with_password_when_2fa_is_off(admin_client, db_session, client, two_step_off):
    register_and_login(client, "target2@example.com")
    target = db_session.scalar(select(User).where(User.email == "target2@example.com"))
    admin = as_role(admin_client, db_session, "super_admin")
    db_session.execute(AdminSession.__table__.update().where(AdminSession.admin_id == admin.id)
                       .values(reauth_at=datetime.now(timezone.utc) - timedelta(hours=1)))
    db_session.commit()
    r = admin_client.request("DELETE", f"/admin/v1/users/{target.id}", json={"reason": "asked by user"})
    assert r.status_code == 403 and "password" in r.json()["detail"]
    assert admin_client.post("/admin/v1/auth/reauth", json={"password": "not-my-password"}).status_code == 401
    assert admin_client.post("/admin/v1/auth/reauth", json={"password": PASSWORD}).status_code == 200
    r = admin_client.request("DELETE", f"/admin/v1/users/{target.id}", json={"reason": "asked by user"})
    assert r.status_code == 200, r.text


def test_password_reauth_refused_while_2fa_is_on(admin_client, db_session):
    as_role(admin_client, db_session, "super_admin")
    assert admin_client.post("/admin/v1/auth/reauth", json={"password": PASSWORD}).status_code == 401


def test_invite_without_authenticator_when_2fa_is_off(admin_client, db_session, two_step_off):
    role = db_session.scalar(select(Role).where(Role.key == "support_agent"))
    _, token = create_invite(db_session, "noqr@example.com", [role.id], None)
    db_session.commit()
    r = admin_client.post("/admin/v1/auth/invite/accept",
                          json={"token": token, "full_name": "No QR", "password": PASSWORD})
    assert r.status_code == 200, r.text
    assert r.json()["recovery_codes"] == []
    stored = db_session.scalar(select(AdminUser).where(AdminUser.email == "noqr@example.com"))
    db_session.refresh(stored)
    assert stored.status == "active" and stored.totp_enabled is False
    r = admin_client.post("/admin/v1/auth/login", json={"email": "noqr@example.com", "password": PASSWORD})
    assert r.json()["step"] == "done"


def test_cli_creates_password_superadmin_only_when_2fa_is_off(engine, db_session, monkeypatch):
    from app.admin import cli
    from app.config import get_settings

    monkeypatch.setattr(cli, "engine", engine)
    monkeypatch.setattr(cli, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    settings = get_settings()
    assert cli.main(["create-superadmin", "--email", "boss@example.com", "--password", PASSWORD]) == 2  # 2FA on
    monkeypatch.setattr(settings, "admin_require_2fa", False)
    assert cli.main(["create-superadmin", "--email", "boss@example.com", "--password", "Short@123"]) == 2
    assert cli.main(["create-superadmin", "--email", "Boss@example.com", "--password", "Short@123",
                     "--allow-weak-password"]) == 0
    monkeypatch.setattr(settings, "environment", "production")
    assert cli.main(["create-superadmin", "--email", "boss2@example.com", "--password", "Short@123",
                     "--allow-weak-password"]) == 2
    db_session.expire_all()
    boss = db_session.scalar(select(AdminUser).where(AdminUser.email == "boss@example.com"))
    assert boss.status == "active" and [r.key for r in boss.roles] == ["super_admin"]
    assert admin_security.verify_password("Short@123", boss.password_hash)


def test_lockout_after_five_failures_is_audited(admin_client, db_session):
    admin, secret = make_admin(db_session, "lock@example.com", "analyst")
    for _ in range(5):
        r = admin_client.post("/admin/v1/auth/login", json={"email": "lock@example.com", "password": "wrong-password!"})
        assert r.status_code == 401
    r = admin_client.post("/admin/v1/auth/login", json={"email": "lock@example.com", "password": PASSWORD})
    assert r.status_code == 423
    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(AuditLog).where(
        AuditLog.action == "admin.locked", AuditLog.target_id == str(admin.id))) == 1


def test_login_rate_limited_per_ip(admin_client):
    codes = [admin_client.post("/admin/v1/auth/login", json={"email": f"x{i}@example.com", "password": "nope"}).status_code
             for i in range(11)]
    assert codes[:10] == [401] * 10 and codes[10] == 429


def test_audit_log_is_append_only(db_session):
    from sqlalchemy.exc import DBAPIError

    db_session.add(AuditLog(actor_type="system", action="test.row"))
    db_session.commit()
    with pytest.raises(DBAPIError):
        db_session.execute(AuditLog.__table__.update().values(action="changed"))
        db_session.commit()
    db_session.rollback()
    with pytest.raises(DBAPIError):
        db_session.execute(AuditLog.__table__.delete())
        db_session.commit()
    db_session.rollback()


# ------------------------------------------------------------------ token separation


def test_tokens_are_not_interchangeable(client, admin_client, db_session):
    user_headers = register_and_login(client, "sep@example.com")
    user_token = user_headers["Authorization"].split()[1]
    admin = as_role(admin_client, db_session, "super_admin")
    admin_token = admin_client.cookies.get(ACCESS_COOKIE)

    # admin token on the product API
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {admin_token}"}).status_code == 401
    # user token on the admin API
    admin_client.cookies.set(ACCESS_COOKIE, user_token)
    assert admin_client.get("/admin/v1/auth/me").status_code == 401
    # a token with the right audience but the product secret is still refused
    from jose import jwt

    forged = jwt.encode({"sub": str(admin.id), "sid": str(uuid.uuid4()), "aud": "ideaform-admin",
                         "exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
                        "test-secret-not-for-production", algorithm="HS256")
    admin_client.cookies.set(ACCESS_COOKIE, forged)
    assert admin_client.get("/admin/v1/auth/me").status_code == 401
    # product tokens without the audience (issued before it existed) are refused
    old = jwt.encode({"sub": "x", "exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
                     "test-secret-not-for-production", algorithm="HS256")
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {old}"}).status_code == 401


# ------------------------------------------------------------------ permission matrix

# (method, path, permission, body)
ENDPOINTS = [
    ("GET", "/admin/v1/metrics/overview", "dashboard.read", None),
    ("GET", "/admin/v1/metrics/signups", "metrics.read", None),
    ("GET", "/admin/v1/users", "users.read", None),
    ("PATCH", f"/admin/v1/users/{NIL}", "users.write", {"full_name": "x"}),
    ("POST", f"/admin/v1/users/{NIL}/suspend", "users.suspend", {"reason": "abuse"}),
    ("POST", f"/admin/v1/users/{NIL}/force-logout", "users.force_logout", None),
    ("DELETE", f"/admin/v1/users/{NIL}", "users.delete", {"reason": "asked"}),
    ("POST", f"/admin/v1/users/{NIL}/export", "users.export_data", {"reason": "asked"}),
    ("POST", f"/admin/v1/users/{NIL}/impersonate", "users.impersonate", {"reason": "debug"}),
    ("GET", "/admin/v1/projects", "projects.read", None),
    ("GET", f"/admin/v1/projects/{NIL}/content?reason=ticket", "projects.read_content", None),
    ("POST", f"/admin/v1/runs/{NIL}/retry", "runs.manage", None),
    ("GET", "/admin/v1/tickets", "tickets.read", None),
    ("POST", f"/admin/v1/tickets/{NIL}/messages", "tickets.reply", {"body": "hi"}),
    ("POST", f"/admin/v1/tickets/{NIL}/assign", "tickets.assign", {"unassign": True}),
    ("POST", "/admin/v1/canned-responses", "tickets.manage", {"title": "Hello", "body": "Hi there"}),
    ("GET", "/admin/v1/plans", "billing.read", None),
    ("POST", f"/admin/v1/users/{NIL}/plan", "billing.write", {"plan_id": NIL}),
    ("GET", "/admin/v1/kb/sources", "kb.manage", None),
    ("GET", "/admin/v1/announcements", "announcements.manage", None),
    ("PUT", "/admin/v1/settings", "settings.write", {"values": {}}),
    ("GET", "/admin/v1/system/queues", "system.read", None),
    ("GET", "/admin/v1/admins", "admins.manage", None),
    ("GET", "/admin/v1/permissions", "roles.manage", None),
    ("GET", "/admin/v1/audit", "audit.read", None),
]


@pytest.mark.parametrize("role_key", list(ROLES))
def test_permission_matrix(admin_client, db_session, role_key):
    as_role(admin_client, db_session, role_key)
    granted = set(ROLES[role_key][2])
    for method, path, perm, body in ENDPOINTS:
        r = admin_client.request(method, path, json=body)
        if perm in granted:
            assert r.status_code != 403, f"{role_key} should reach {method} {path}: {r.text}"
        else:
            assert r.status_code == 403, f"{role_key} must not reach {method} {path} ({r.status_code})"


def test_matrix_covers_every_permission():
    from app.db.seed_data import ALL_PERMISSIONS

    assert {e[2] for e in ENDPOINTS} == set(ALL_PERMISSIONS)


def test_cannot_grant_more_than_you_have_or_change_own_roles(admin_client, db_session):
    me = as_role(admin_client, db_session, "admin")
    super_role = db_session.scalar(select(Role).where(Role.key == "super_admin"))
    # Admin lacks admins.manage entirely
    r = admin_client.post("/admin/v1/admins/invite", json={"email": "n@example.com", "role_ids": [str(super_role.id)]})
    assert r.status_code == 403

    boss = as_role(admin_client, db_session, "super_admin")
    r = admin_client.patch(f"/admin/v1/admins/{boss.id}", json={"role_ids": [str(super_role.id)]})
    assert r.status_code == 403  # own roles
    # the last Super Admin keeps the role
    analyst = db_session.scalar(select(Role).where(Role.key == "analyst"))
    other, _ = make_admin(db_session, "boss2@example.com", "super_admin")
    assert admin_client.patch(f"/admin/v1/admins/{other.id}", json={"role_ids": [str(analyst.id)]}).status_code == 200
    # now boss is the only Super Admin; nobody else can remove it, and it cannot remove its own
    r = admin_client.post(f"/admin/v1/admins/{boss.id}/disable")
    assert r.status_code == 403
    del me


def test_disabling_an_admin_revokes_sessions(admin_client, db_session):
    victim, _ = make_admin(db_session, "victim@example.com", "analyst")
    other_client = TestClient(admin_app)
    sign_in_directly(other_client, db_session, victim)
    assert other_client.get("/admin/v1/auth/me").status_code == 200
    as_role(admin_client, db_session, "super_admin")
    assert admin_client.post(f"/admin/v1/admins/{victim.id}/disable").status_code == 200
    assert other_client.get("/admin/v1/auth/me").status_code == 401


def test_reauth_required_for_sensitive_actions(admin_client, db_session, client):
    register_and_login(client, "target@example.com")
    target = db_session.scalar(select(User).where(User.email == "target@example.com"))
    admin = as_role(admin_client, db_session, "super_admin")
    db_session.execute(AdminSession.__table__.update().where(AdminSession.admin_id == admin.id)
                       .values(reauth_at=datetime.now(timezone.utc) - timedelta(hours=1)))
    db_session.commit()
    r = admin_client.request("DELETE", f"/admin/v1/users/{target.id}", json={"reason": "asked by user"})
    assert r.status_code == 403 and r.headers.get("X-Reauth-Required") == "true"


# ------------------------------------------------------------------ audit on every write


def test_every_admin_write_is_audited(admin_client, db_session, client):
    register_and_login(client, "aud@example.com")
    user = db_session.scalar(select(User).where(User.email == "aud@example.com"))
    pro = db_session.scalar(select(Plan).where(Plan.key == "pro"))
    as_role(admin_client, db_session, "super_admin")
    writes = [
        ("PATCH", f"/admin/v1/users/{user.id}", {"full_name": "Audited"}),
        ("POST", f"/admin/v1/users/{user.id}/notes", {"body": "Called about billing"}),
        ("POST", f"/admin/v1/users/{user.id}/verify-email", None),
        ("POST", f"/admin/v1/users/{user.id}/plan", {"plan_id": str(pro.id)}),
        ("POST", f"/admin/v1/users/{user.id}/force-logout", None),
        ("POST", f"/admin/v1/users/{user.id}/suspend", {"reason": "spam"}),
        ("POST", f"/admin/v1/users/{user.id}/reactivate", None),
        ("POST", "/admin/v1/announcements", {"title": "Maintenance tonight", "level": "warning"}),
        ("PUT", "/admin/v1/settings", {"values": {"signup_mode": "invite_only"}}),
        ("POST", "/admin/v1/canned-responses", {"title": "Thanks", "body": "Thanks for writing in."}),
        ("POST", "/admin/v1/roles", {"key": "auditor", "name": "Auditor", "permissions": ["audit.read"]}),
        ("POST", "/admin/v1/admins/invite", {"email": "new@example.com",
                                             "role_ids": [str(db_session.scalar(select(Role.id).where(Role.key == 'analyst')))]}),
        ("POST", "/admin/v1/plans", {"key": "edu", "name": "Education", "price_cents": 0, "interval": "none"}),
    ]
    for method, path, body in writes:
        before = audit_count(db_session)
        r = admin_client.request(method, path, json=body)
        assert r.status_code < 300, f"{method} {path}: {r.text}"
        assert audit_count(db_session) > before, f"no audit row for {method} {path}"
    row = db_session.scalar(select(AuditLog).where(AuditLog.action == "user.suspended"))
    assert row.before["status"] == "active" and row.after["status"] == "suspended" and row.reason == "spam"


# ------------------------------------------------------------------ users: suspension, deletion


def test_suspension_logs_the_user_out(admin_client, db_session, client):
    headers = register_and_login(client, "sus@example.com")
    assert client.get("/auth/me", headers=headers).status_code == 200
    user = db_session.scalar(select(User).where(User.email == "sus@example.com"))
    as_role(admin_client, db_session, "admin")
    assert admin_client.post(f"/admin/v1/users/{user.id}/suspend", json={"reason": "chargeback"}).status_code == 200

    r = client.get("/auth/me", headers=headers)
    assert r.status_code in (401, 403)
    login = client.post("/auth/login", json={"email": "sus@example.com", "password": "password123"})
    assert login.status_code == 403 and "suspended" in login.json()["detail"]

    assert admin_client.post(f"/admin/v1/users/{user.id}/reactivate").status_code == 200
    assert client.get("/auth/me", headers=headers).status_code == 401  # old token stays dead
    assert client.post("/auth/login", json={"email": "sus@example.com", "password": "password123"}).status_code == 200


def test_delete_and_restore_and_purge(admin_client, db_session, client):
    register_and_login(client, "gone@example.com")
    user = db_session.scalar(select(User).where(User.email == "gone@example.com"))
    as_role(admin_client, db_session, "admin")
    r = admin_client.request("DELETE", f"/admin/v1/users/{user.id}", json={"reason": "user asked"})
    assert r.status_code == 200 and r.json()["status"] == "pending_deletion"
    assert client.post("/auth/login", json={"email": "gone@example.com", "password": "password123"}).status_code == 403
    assert admin_client.post(f"/admin/v1/users/{user.id}/restore").status_code == 200

    from app.services import accounts

    db_session.expire_all()
    accounts.request_deletion(db_session, user, "user")
    user.deleted_at = datetime.now(timezone.utc) - timedelta(days=31)
    db_session.commit()
    assert accounts.purge_due(db_session) == 1
    db_session.expire_all()
    purged = db_session.get(User, user.id)
    assert purged.status == "deleted" and "gone@" not in purged.email
    # the audit trail still names the user id, without the email
    rows = db_session.scalars(select(AuditLog).where(AuditLog.target_id == str(user.id))).all()
    assert rows and all("gone@example.com" not in str(r.before) + str(r.after) for r in rows)


def test_data_export_zip(client, db_session, monkeypatch):
    import zipfile
    from io import BytesIO

    from app.services import accounts, jobs

    monkeypatch.setattr(jobs, "dispatch", lambda name, *args, **kw: None)
    headers = register_and_login(client, "exp@example.com")
    client.post("/support/tickets", json={"subject": "Help me", "body": "Something broke today"}, headers=headers)
    req = client.post("/account/data-export", headers=headers).json()
    accounts.run_export(db_session, uuid.UUID(req["id"]))
    r = client.get(f"/account/data-requests/{req['id']}/download", headers=headers)
    assert r.status_code == 200
    names = zipfile.ZipFile(BytesIO(r.content)).namelist()
    assert {"profile.json", "projects.json", "tickets.json", "usage.json"} <= set(names)


def test_user_can_delete_own_account(client):
    headers = register_and_login(client, "self@example.com")
    bad = client.post("/account/delete", json={"password": "nope", "confirm": "DELETE"}, headers=headers)
    assert bad.status_code == 403
    ok = client.post("/account/delete", json={"password": "password123", "confirm": "DELETE"}, headers=headers)
    assert ok.status_code == 202
    assert client.get("/auth/me", headers=headers).status_code == 401


# ------------------------------------------------------------------ support


def test_internal_notes_never_reach_the_user(admin_client, db_session, client):
    headers = register_and_login(client, "help@example.com")
    other = register_and_login(client, "nosy@example.com")
    ticket = client.post("/support/tickets", json={"subject": "Export fails", "category": "Bug",
                                                   "body": "The PDF export spins forever."}, headers=headers).json()
    assert client.get(f"/support/tickets/{ticket['id']}", headers=other).status_code == 404

    as_role(admin_client, db_session, "support_agent")
    inbox = admin_client.get("/admin/v1/tickets?view=unassigned").json()
    assert inbox["total"] == 1 and inbox["items"][0]["sla_due_at"]
    admin_client.post(f"/admin/v1/tickets/{ticket['id']}/messages",
                      json={"body": "Customer is on the free plan; reproduce first.", "internal": True})
    r = admin_client.post(f"/admin/v1/tickets/{ticket['id']}/messages", json={"body": "We are looking at it now."})
    detail = r.json()
    assert detail["status"] == "pending" and detail["first_response_at"]
    assert len(detail["messages"]) == 3

    mine = client.get(f"/support/tickets/{ticket['id']}", headers=headers).json()
    bodies = [m["body"] for m in mine["messages"]]
    assert "We are looking at it now." in bodies
    assert not any("reproduce first" in b for b in bodies)
    assert all("is_internal_note" not in m for m in mine["messages"])

    client.post(f"/support/tickets/{ticket['id']}/messages", json={"body": "Thanks!"}, headers=headers)
    assert client.get(f"/support/tickets/{ticket['id']}", headers=headers).json()["status"] == "open"


# ------------------------------------------------------------------ platform, plans, usage


def test_signup_mode_and_announcements(admin_client, db_session, client):
    as_role(admin_client, db_session, "super_admin")
    admin_client.put("/admin/v1/settings", json={"values": {"signup_mode": "closed"}})
    assert client.post("/auth/register", json={"email": "late@example.com", "password": "password123"}).status_code == 403
    admin_client.put("/admin/v1/settings", json={"values": {"signup_mode": "open"}})
    assert client.post("/auth/register", json={"email": "late@example.com", "password": "password123"}).status_code == 201

    admin_client.post("/admin/v1/announcements", json={"title": "New export formats", "body": "Word is here."})
    items = client.get("/platform/announcements").json()
    assert [a["title"] for a in items] == ["New export formats"]
    assert client.get("/platform/config").json()["signup_mode"] == "open"


def test_maintenance_mode_blocks_the_app(admin_client, db_session, client):
    headers = register_and_login(client, "maint@example.com")
    as_role(admin_client, db_session, "super_admin")
    admin_client.put("/admin/v1/settings", json={"values": {"maintenance_mode": True}})
    r = client.get("/auth/me", headers=headers)
    assert r.status_code == 503 and r.headers.get("X-Maintenance") == "true"
    admin_client.put("/admin/v1/settings", json={"values": {"maintenance_mode": False}})
    assert client.get("/auth/me", headers=headers).status_code == 200


def test_impersonation_is_read_only_and_audited(admin_client, db_session, client):
    register_and_login(client, "view@example.com")
    user = db_session.scalar(select(User).where(User.email == "view@example.com"))
    as_role(admin_client, db_session, "super_admin")
    r = admin_client.post(f"/admin/v1/users/{user.id}/impersonate", json={"reason": "ticket #1001"})
    assert r.status_code == 200
    token = {"Authorization": f"Bearer {r.json()['token']}"}
    me = client.get("/auth/me", headers=token).json()
    assert me["impersonated"] is True and me["email"] == "view@example.com"
    blocked = client.post("/projects", json={"title": "Nope", "idea_text": "x" * 40}, headers=token)
    assert blocked.status_code == 403
    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == "user.impersonated")) == 1


def test_register_assigns_free_plan_and_me_shows_limits(client):
    headers = register_and_login(client, "plan@example.com")
    me = client.get("/auth/me", headers=headers).json()
    assert me["status"] == "active"
    assert me["limits"]["plan"]["key"] == "free"
    assert me["limits"]["max_runs_per_month"] == 30


def test_finished_runs_are_counted_in_usage(client, db_session, project):
    run = AgentRun(project_id=uuid.UUID(project["id"]), agent_name="research", status="running",
                   started_at=datetime.now(timezone.utc))
    db_session.add(run)
    db_session.commit()
    run.status, run.finished_at, run.tokens_in, run.tokens_out = "succeeded", datetime.now(timezone.utc), 300, 200
    db_session.commit()
    child = AgentRun(project_id=uuid.UUID(project["id"]), agent_name="evaluation", status="succeeded",
                     parent_run_id=run.id, tokens_in=10, tokens_out=10, finished_at=datetime.now(timezone.utc))
    db_session.add(child)
    db_session.commit()
    db_session.expire_all()
    row = db_session.scalar(select(UsageDaily))
    assert (row.tokens_in, row.tokens_out, row.runs) == (300, 200, 1)  # child steps are in the parent


def test_monthly_run_limit_returns_429(client, db_session, auth, project):
    user = db_session.scalar(select(User).where(User.email == "alice@example.com"))
    db_session.add(UsageDaily(user_id=user.id, day=datetime.now(timezone.utc).date(), runs=30))
    db_session.commit()
    r = client.post(f"/projects/{project['id']}/analyse", json={}, headers=auth)
    assert r.status_code == 429 and "runs a month" in r.json()["detail"]
    assert r.headers.get("Retry-After")


def test_project_limit(client, db_session, auth):
    free = db_session.scalar(select(Plan).where(Plan.key == "free"))
    free.max_projects = 1
    db_session.commit()
    idea = "A marketplace that matches students with verified tutors near campus."
    assert client.post("/projects", json={"title": "First", "idea_text": idea}, headers=auth).status_code == 201
    assert client.post("/projects", json={"title": "Second", "idea_text": idea}, headers=auth).status_code == 429


def test_password_reset_link(client, db_session, monkeypatch):
    from app.core.security import create_reset_token

    headers = register_and_login(client, "reset@example.com")
    user = db_session.scalar(select(User).where(User.email == "reset@example.com"))
    token = create_reset_token(str(user.id), user.token_version)
    assert client.post("/auth/password-reset/confirm", json={"token": token, "password": "new-password-9"}).status_code == 200
    assert client.get("/auth/me", headers=headers).status_code == 401  # signed out everywhere
    assert client.post("/auth/password-reset/confirm", json={"token": token, "password": "again-password-9"}).status_code == 400
    assert client.post("/auth/login", json={"email": "reset@example.com", "password": "new-password-9"}).status_code == 200


def test_projects_content_needs_reason_and_is_audited(admin_client, db_session, client, project):
    as_role(admin_client, db_session, "support_agent")
    assert admin_client.get(f"/admin/v1/projects/{project['id']}/content").status_code == 422
    r = admin_client.get(f"/admin/v1/projects/{project['id']}/content?reason=ticket 1000 asks about scores")
    assert r.status_code == 200 and r.json()["version"]["idea_text"]
    db_session.expire_all()
    row = db_session.scalar(select(AuditLog).where(AuditLog.action == "project.content_viewed"))
    assert row.reason == "ticket 1000 asks about scores"
