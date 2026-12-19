"""Areas the founder compares for a project (geocoded places, shown on the map).

Revision ID: 0010
Revises: 0009
"""

from __future__ import annotations

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE projects ADD COLUMN IF NOT EXISTS areas JSONB")


def downgrade() -> None:
    op.execute("ALTER TABLE projects DROP COLUMN IF EXISTS areas")
