"""Reference data the platform needs to work: permissions, roles, plans and settings.

The migrations call these functions (so a fresh database is ready), and so does the test
suite after building its schema. Every insert is idempotent (ON CONFLICT DO NOTHING), so
running them again never overwrites what an admin changed.
"""

from __future__ import annotations

import json

from sqlalchemy import text
from sqlalchemy.engine import Connection

# (key, area, description)
PERMISSIONS: tuple[tuple[str, str, str], ...] = (
    ("dashboard.read", "dashboard", "See the overview dashboard"),
    ("metrics.read", "dashboard", "See signup, usage and run metrics"),
    ("users.read", "users", "Search and view user accounts"),
    ("users.write", "users", "Edit user profiles, plans and notes"),
    ("users.suspend", "users", "Suspend and reactivate accounts"),
    ("users.force_logout", "users", "Sign a user out of every device"),
    ("users.delete", "users", "Delete and restore accounts"),
    ("users.export_data", "users", "Export a user's data"),
    ("users.impersonate", "users", "Open a read-only view as a user"),
    ("projects.read", "projects", "List projects and their metadata"),
    ("projects.read_content", "projects", "Read project content (with a recorded reason)"),
    ("runs.manage", "projects", "Retry and cancel analysis runs and scrape jobs"),
    ("tickets.read", "support", "Read support tickets"),
    ("tickets.reply", "support", "Reply to tickets and add internal notes"),
    ("tickets.assign", "support", "Assign tickets"),
    ("tickets.manage", "support", "Change ticket status and priority, manage canned replies"),
    ("billing.read", "billing", "See plans and subscriptions"),
    ("billing.write", "billing", "Change plans and a user's plan"),
    ("kb.manage", "content", "Manage knowledge base sources"),
    ("announcements.manage", "content", "Publish announcements"),
    ("settings.write", "platform", "Change platform settings"),
    ("system.read", "platform", "See system health and queues"),
    ("admins.manage", "team", "Invite, edit and disable admins"),
    ("roles.manage", "team", "Create and edit roles"),
    ("audit.read", "team", "Read and export the audit log"),
)
ALL_PERMISSIONS = tuple(p[0] for p in PERMISSIONS)

_ADMIN_EXCLUDED = {"users.impersonate", "billing.write", "settings.write", "admins.manage", "roles.manage"}
_TICKETS = ("tickets.read", "tickets.reply", "tickets.assign", "tickets.manage")

# key -> (name, description, permissions)
ROLES: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "super_admin": ("Super Admin", "Full access, including team, roles and settings.", ALL_PERMISSIONS),
    "admin": (
        "Admin",
        "Runs the platform day to day; cannot change the team, roles, settings or billing.",
        tuple(p for p in ALL_PERMISSIONS if p not in _ADMIN_EXCLUDED),
    ),
    "support_agent": (
        "Support Agent",
        "Answers tickets and looks up the accounts and projects behind them.",
        ("dashboard.read", "metrics.read", "users.read", "projects.read", "projects.read_content", *_TICKETS),
    ),
    "billing_manager": (
        "Billing Manager",
        "Manages plans and subscriptions and answers billing tickets.",
        ("dashboard.read", "metrics.read", "users.read", "tickets.read", "tickets.reply", "billing.read", "billing.write"),
    ),
    "content_curator": (
        "Content Curator",
        "Curates the knowledge base and publishes announcements.",
        ("dashboard.read", "metrics.read", "projects.read", "kb.manage", "announcements.manage"),
    ),
    "analyst": (
        "Analyst",
        "Read-only access to metrics, users, projects, billing and system health.",
        ("dashboard.read", "metrics.read", "users.read", "projects.read", "billing.read", "system.read"),
    ),
}
SYSTEM_ROLES = tuple(ROLES)
SUPER_ADMIN = "super_admin"

# key -> (name, price_cents, daily_token_limit, max_projects, max_runs_per_month, features)
PLANS: dict[str, tuple[str, int, int | None, int | None, int | None, dict]] = {
    "free": ("Free", 0, 200_000, 5, 30, {"exports": ["markdown"], "priority_support": False}),
    "pro": ("Pro", 1900, 1_000_000, 50, 300, {"exports": ["markdown", "pdf", "docx"], "priority_support": False}),
    "team": ("Team", 4900, 3_000_000, None, 1000, {"exports": ["markdown", "pdf", "docx"], "priority_support": True}),
}
DEFAULT_PLAN = "free"

SETTINGS: dict[str, object] = {
    "signup_mode": "open",  # open | invite_only | closed
    "maintenance_mode": False,
    "maintenance_message": "IdeaForm is being updated. Please try again in a few minutes.",
    "default_limits": {"daily_token_limit": 200_000, "max_projects": 5, "max_runs_per_month": 30},
    "feature_flags": {"support_center": True, "data_export": True, "self_service_delete": True},
}


def seed_rbac(conn: Connection) -> None:
    for key, area, description in PERMISSIONS:
        conn.execute(
            text("INSERT INTO permissions (key, area, description) VALUES (:k, :a, :d) ON CONFLICT (key) DO NOTHING"),
            {"k": key, "a": area, "d": description},
        )
    for key, (name, description, perms) in ROLES.items():
        conn.execute(
            text(
                "INSERT INTO roles (key, name, description, is_system) VALUES (:k, :n, :d, true) "
                "ON CONFLICT (key) DO NOTHING"
            ),
            {"k": key, "n": name, "d": description},
        )
        for perm in perms:
            conn.execute(
                text(
                    "INSERT INTO role_permissions (role_id, permission_id) "
                    "SELECT r.id, p.id FROM roles r, permissions p WHERE r.key = :r AND p.key = :p "
                    "ON CONFLICT DO NOTHING"
                ),
                {"r": key, "p": perm},
            )


def seed_plans(conn: Connection) -> None:
    for key, (name, price, tokens, projects, runs, features) in PLANS.items():
        conn.execute(
            text(
                "INSERT INTO plans (key, name, price_cents, currency, interval, daily_token_limit, "
                "max_projects, max_runs_per_month, features, is_active) VALUES "
                "(:k, :n, :p, 'usd', :i, :t, :mp, :mr, CAST(:f AS jsonb), true) ON CONFLICT (key) DO NOTHING"
            ),
            {"k": key, "n": name, "p": price, "i": "none" if price == 0 else "month", "t": tokens,
             "mp": projects, "mr": runs, "f": json.dumps(features)},
        )


def seed_settings(conn: Connection) -> None:
    for key, value in SETTINGS.items():
        conn.execute(
            text("INSERT INTO platform_settings (key, value) VALUES (:k, CAST(:v AS jsonb)) ON CONFLICT (key) DO NOTHING"),
            {"k": key, "v": json.dumps(value)},
        )


def seed_all(conn: Connection) -> None:
    seed_rbac(conn)
    seed_plans(conn)
    seed_settings(conn)
