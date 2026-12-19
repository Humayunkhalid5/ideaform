"""Migrations build the whole schema from an empty database and tear it down again.

Uses a scratch database next to TEST_DATABASE_URL (``<name>_migrations``), created and
dropped by the test. Skipped when the database server refuses CREATE DATABASE.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

from tests.conftest import TEST_DATABASE_URL

BACKEND = Path(__file__).resolve().parents[1]


def _alembic(url: str, *args: str) -> None:
    env = dict(os.environ, DATABASE_URL=url, ENVIRONMENT="test")
    result = subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND, env=env,
                            capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stderr[-3000:]


@pytest.fixture
def scratch_url():
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL is not set")
    base = make_url(TEST_DATABASE_URL)
    name = f"{base.database}_migrations"
    admin_engine = create_engine(base.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin_engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
            conn.execute(text(f'CREATE DATABASE "{name}"'))
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"cannot create a scratch database: {exc}")
    yield base.set(database=name).render_as_string(hide_password=False)
    with admin_engine.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    admin_engine.dispose()


def test_upgrade_from_empty_and_downgrade(scratch_url):
    _alembic(scratch_url, "upgrade", "head")
    engine = create_engine(scratch_url)
    with engine.connect() as conn:
        tables = set(inspect(conn).get_table_names())
        assert {"admin_users", "roles", "permissions", "audit_logs", "plans", "usage_daily", "support_tickets",
                "ticket_messages", "announcements", "platform_settings", "subscriptions", "data_requests"} <= tables
        assert conn.execute(text("SELECT count(*) FROM roles")).scalar() == 6
        assert conn.execute(text("SELECT count(*) FROM plans")).scalar() == 3
        user_columns = {c["name"] for c in inspect(conn).get_columns("users")}
        assert {"status", "token_version", "plan_id"} <= user_columns

        # every table the models declare exists after the migrations
        import app.models  # noqa: F401
        from app.db.base import Base

        assert set(Base.metadata.tables) <= tables
    engine.dispose()

    _alembic(scratch_url, "downgrade", "0010")
    engine = create_engine(scratch_url)
    with engine.connect() as conn:
        tables = set(inspect(conn).get_table_names())
        assert "admin_users" not in tables and "audit_logs" not in tables
        assert "status" not in {c["name"] for c in inspect(conn).get_columns("users")}
    engine.dispose()

    _alembic(scratch_url, "downgrade", "base")
    engine = create_engine(scratch_url)
    with engine.connect() as conn:
        assert set(inspect(conn).get_table_names()) <= {"alembic_version"}
    engine.dispose()
    _alembic(scratch_url, "upgrade", "head")  # and back up again
