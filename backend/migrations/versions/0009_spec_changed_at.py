"""When a version's specification last changed (drives the automatic update after edits).

Revision ID: 0009
Revises: 0008
"""

from __future__ import annotations

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE project_versions ADD COLUMN IF NOT EXISTS spec_changed_at TIMESTAMPTZ")


def downgrade() -> None:
    op.execute("ALTER TABLE project_versions DROP COLUMN IF EXISTS spec_changed_at")
