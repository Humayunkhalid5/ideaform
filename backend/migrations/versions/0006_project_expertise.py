"""Project expertise mode: non_technical (IdeaForm completes the requirements) or technical.

``0001`` builds its tables from the current models, so on a fresh database the column
already exists; every statement is therefore idempotent.

Revision ID: 0006
Revises: 0005
"""

from __future__ import annotations

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE projects ADD COLUMN IF NOT EXISTS expertise TEXT NOT NULL DEFAULT 'technical'"
    )
    op.execute("ALTER TABLE projects DROP CONSTRAINT IF EXISTS ck_projects_expertise")
    op.execute(
        "ALTER TABLE projects ADD CONSTRAINT ck_projects_expertise "
        "CHECK (expertise IN ('non_technical', 'technical'))"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE projects DROP CONSTRAINT IF EXISTS ck_projects_expertise")
    op.execute("ALTER TABLE projects DROP COLUMN IF EXISTS expertise")
