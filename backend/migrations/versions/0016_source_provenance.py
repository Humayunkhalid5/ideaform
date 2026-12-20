"""Provenance metadata on research sources: verbatim evidence quotes, verified flag, location.

``url`` and ``content_hash`` already exist. Idempotent: safe to run on a database that has
some of these columns already.

Revision ID: 0016
Revises: 0015
"""

from __future__ import annotations

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE research_sources ADD COLUMN IF NOT EXISTS evidence_quotes JSONB NOT NULL DEFAULT '[]'::jsonb")
    op.execute("ALTER TABLE research_sources ADD COLUMN IF NOT EXISTS verified BOOLEAN NOT NULL DEFAULT false")
    op.execute("ALTER TABLE research_sources ADD COLUMN IF NOT EXISTS location TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE research_sources DROP COLUMN IF EXISTS location")
    op.execute("ALTER TABLE research_sources DROP COLUMN IF EXISTS verified")
    op.execute("ALTER TABLE research_sources DROP COLUMN IF EXISTS evidence_quotes")
