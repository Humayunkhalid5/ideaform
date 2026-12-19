"""Admin command line (run from backend/ with the backend venv).

    python -m app.admin.cli create-superadmin --email you@example.com
        Prints a one-time setup link (valid 48 hours). Open it, choose a password and scan the
        QR code with an authenticator app. No password is ever chosen for you.

    python -m app.admin.cli create-superadmin --email you@example.com --password "..."
        Only while ADMIN_REQUIRE_2FA is off: creates a ready-to-use account with that password
        (sign in with email and password, no QR code). The password must meet the admin policy
        (12+ characters, not common); --allow-weak-password skips that outside production.

    python -m app.admin.cli nightly
        Runs the nightly jobs by hand (purge accounts deleted 30+ days ago, close tickets
        resolved 7+ days ago, remove expired exports). Celery beat runs them in production.

    python -m app.admin.cli list-admins
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy import func, select

from app.db.seed_data import SUPER_ADMIN, seed_all
from app.db.session import SessionLocal, engine
from app.models.admin import AdminUser, Role
from app.services import audit


def create_superadmin_with_password(email: str, password: str, allow_weak: bool) -> int:
    from app.admin.core import security
    from app.admin.services.accounts import set_roles
    from app.config import get_settings

    settings = get_settings()
    if settings.admin_2fa_required:
        print("--password works only while ADMIN_REQUIRE_2FA is off. Leave it out to get a setup link.",
              file=sys.stderr)
        return 2
    email = email.strip().lower()
    problem = security.password_problem(password, email)
    if problem and not (allow_weak and settings.environment != "production"):
        print(f"{problem} (--allow-weak-password skips this check outside production)", file=sys.stderr)
        return 2
    with engine.begin() as conn:
        seed_all(conn)
    with SessionLocal() as db:
        if db.scalar(select(AdminUser).where(func.lower(AdminUser.email) == email)) is not None:
            print(f"An admin with {email} already exists.", file=sys.stderr)
            return 1
        admin = AdminUser(email=email, full_name=email.split("@")[0], status="active",
                          password_hash=security.hash_password(password), totp_enabled=False)
        db.add(admin)
        db.flush()
        set_roles(db, admin, [db.scalar(select(Role.id).where(Role.key == SUPER_ADMIN))], None)
        audit.record(db, actor_type="system", actor_id=None, action="admin.superadmin_created",
                     target_type="admin", target_id=admin.id,
                     after={"email": email, "via": "cli", "weak_password_allowed": bool(problem)})
        db.commit()
    print(f"Super Admin {email} created. Sign in at {settings.admin_url} with this email and password.")
    return 0


def create_superadmin(email: str) -> int:
    from app.admin.services.accounts import create_invite, invite_link

    with engine.begin() as conn:
        seed_all(conn)  # roles must exist (idempotent)
    with SessionLocal() as db:
        role = db.scalar(select(Role).where(Role.key == SUPER_ADMIN))
        existing = db.scalar(select(AdminUser).where(AdminUser.email == email.lower()))
        if existing is not None and existing.status != "invited":
            print(f"An admin with {email} already exists (status {existing.status}).", file=sys.stderr)
            return 1
        invite, token = create_invite(db, email, [role.id], None)
        audit.record(db, actor_type="system", actor_id=None, action="admin.superadmin_invited",
                     target_type="admin_invite", target_id=invite.id, after={"email": invite.email, "via": "cli"})
        db.commit()
        print("Super Admin invitation created for", invite.email)
        print("Open this link within 48 hours to choose a password and set up two-factor sign-in:")
        print()
        print("   ", invite_link(token))
        print()
        return 0


def nightly() -> int:
    from app.services import accounts, support

    with SessionLocal() as db:
        purged = accounts.purge_due(db)
        closed = support.auto_close_resolved(db)
        cleaned = accounts.cleanup_exports(db)
    print(f"purged {purged} account(s), closed {closed} ticket(s), removed {cleaned} expired export(s)")
    return 0


def list_admins() -> int:
    with SessionLocal() as db:
        for admin in db.scalars(select(AdminUser).order_by(AdminUser.created_at)):
            roles = ", ".join(r.name for r in admin.roles) or "-"
            print(f"{admin.email:40} {admin.status:9} {roles}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.admin.cli", description="IdeaForm admin tools")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create-superadmin", help="print a one-time setup link for a Super Admin")
    create.add_argument("--email", required=True)
    create.add_argument("--password", help="only while ADMIN_REQUIRE_2FA is off")
    create.add_argument("--allow-weak-password", action="store_true", help="development only")
    sub.add_parser("nightly", help="run the nightly account and ticket jobs now")
    sub.add_parser("list-admins", help="list admin accounts")
    args = parser.parse_args(argv)
    if args.command == "create-superadmin":
        if args.password is not None:
            return create_superadmin_with_password(args.email, args.password, args.allow_weak_password)
        return create_superadmin(args.email)
    if args.command == "nightly":
        return nightly()
    return list_admins()


if __name__ == "__main__":
    raise SystemExit(main())
