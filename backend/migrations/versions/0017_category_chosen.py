"""Remember whether the user picked the project's category.

A picked category is never replaced by the classifier's guess. Existing projects keep
``false``: nothing recorded who chose their category, so they behave as before.

Revision ID: 0017
Revises: 0016
"""

from __future__ import annotations

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE projects ADD COLUMN IF NOT EXISTS category_chosen BOOLEAN NOT NULL DEFAULT false")


def downgrade() -> None:
    op.execute("ALTER TABLE projects DROP COLUMN IF EXISTS category_chosen")
