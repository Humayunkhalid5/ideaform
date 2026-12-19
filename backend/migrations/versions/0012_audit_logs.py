"""Append-only audit log for admin, user and system actions.

Revision ID: 0012
Revises: 0011
"""

from __future__ import annotations

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from app.models.audit import AUDIT_TRIGGER, AUDIT_TRIGGER_FUNCTION

    op.execute(
        """
        CREATE TABLE audit_logs (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            actor_type TEXT NOT NULL,
            actor_id UUID,
            action TEXT NOT NULL,
            target_type TEXT,
            target_id TEXT,
            reason TEXT,
            ip TEXT,
            user_agent TEXT,
            before JSONB,
            after JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_audit_actor_type CHECK (actor_type IN ('admin', 'user', 'system'))
        )
        """
    )
    op.execute("CREATE INDEX idx_audit_target ON audit_logs (target_type, target_id)")
    op.execute("CREATE INDEX idx_audit_actor ON audit_logs (actor_id, created_at DESC)")
    op.execute("CREATE INDEX idx_audit_created ON audit_logs (created_at DESC)")
    op.execute(AUDIT_TRIGGER_FUNCTION)
    op.execute(AUDIT_TRIGGER)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS audit_logs")
    op.execute("DROP FUNCTION IF EXISTS audit_logs_append_only()")
