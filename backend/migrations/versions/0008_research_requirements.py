"""Requirements suggested from research evidence: source 'research', rationale, evidence.

``0001`` builds its tables from the current models, so on a fresh database these already
exist; every statement is therefore idempotent.

Revision ID: 0008
Revises: 0007
"""

from __future__ import annotations

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE project_requirements ADD COLUMN IF NOT EXISTS rationale TEXT")
    op.execute("ALTER TABLE project_requirements ADD COLUMN IF NOT EXISTS evidence JSONB")
    op.execute("ALTER TABLE project_requirements DROP CONSTRAINT IF EXISTS ck_requirements_source")
    op.execute(
        "ALTER TABLE project_requirements ADD CONSTRAINT ck_requirements_source CHECK "
        "(source IS NULL OR source IN ('extracted', 'user', 'ai_suggestion', 'research'))"
    )


def downgrade() -> None:
    op.execute("DELETE FROM project_requirements WHERE source = 'research'")
    op.execute("ALTER TABLE project_requirements DROP CONSTRAINT IF EXISTS ck_requirements_source")
    op.execute(
        "ALTER TABLE project_requirements ADD CONSTRAINT ck_requirements_source CHECK "
        "(source IS NULL OR source IN ('extracted', 'user', 'ai_suggestion'))"
    )
    op.execute("ALTER TABLE project_requirements DROP COLUMN IF EXISTS evidence")
    op.execute("ALTER TABLE project_requirements DROP COLUMN IF EXISTS rationale")
