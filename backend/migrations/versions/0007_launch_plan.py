"""Startup launch plan: project location and the ``launch_plan`` artifact type.

``0001`` builds its tables from the current models, so on a fresh database these already
exist; every statement is therefore idempotent.

Revision ID: 0007
Revises: 0006
"""

from __future__ import annotations

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

TYPES = ("prd", "architecture", "database_schema", "api_spec", "ui_ux", "business_model",
         "roadmap", "launch_plan", "feasibility_report", "diagram")
OLD_TYPES = tuple(t for t in TYPES if t != "launch_plan")


def _check(types: tuple[str, ...]) -> str:
    return "artifact_type IN (" + ", ".join(repr(t) for t in types) + ")"


def upgrade() -> None:
    op.execute("ALTER TABLE projects ADD COLUMN IF NOT EXISTS location TEXT")
    op.execute("ALTER TABLE project_artifacts DROP CONSTRAINT IF EXISTS ck_artifacts_type")
    op.execute(f"ALTER TABLE project_artifacts ADD CONSTRAINT ck_artifacts_type CHECK ({_check(TYPES)})")


def downgrade() -> None:
    op.execute("DELETE FROM project_artifacts WHERE artifact_type = 'launch_plan'")
    op.execute("ALTER TABLE project_artifacts DROP CONSTRAINT IF EXISTS ck_artifacts_type")
    op.execute(f"ALTER TABLE project_artifacts ADD CONSTRAINT ck_artifacts_type CHECK ({_check(OLD_TYPES)})")
    op.execute("ALTER TABLE projects DROP COLUMN IF EXISTS location")
