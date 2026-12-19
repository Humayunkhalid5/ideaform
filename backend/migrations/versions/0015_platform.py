"""Platform: announcements, settings, subscriptions and data requests.

Seeds the default platform settings (signup mode, maintenance mode, limits, feature flags).

Revision ID: 0015
Revises: 0014
"""

from __future__ import annotations

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from app.db.seed_data import seed_settings

    op.execute(
        """
        CREATE TABLE announcements (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            title TEXT NOT NULL,
            body TEXT NOT NULL DEFAULT '',
            level TEXT NOT NULL DEFAULT 'info',
            audience TEXT NOT NULL DEFAULT 'all',
            starts_at TIMESTAMPTZ,
            ends_at TIMESTAMPTZ,
            created_by UUID REFERENCES admin_users (id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_announcements_level CHECK (level IN ('info', 'warning', 'critical')),
            CONSTRAINT ck_announcements_audience CHECK (audience IN ('all', 'free', 'paid'))
        )
        """
    )
    op.execute(
        """
        CREATE TABLE platform_settings (
            key TEXT PRIMARY KEY,
            value JSONB,
            updated_by UUID REFERENCES admin_users (id) ON DELETE SET NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    seed_settings(op.get_bind())
    op.execute(
        """
        CREATE TABLE subscriptions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            plan_id UUID NOT NULL REFERENCES plans (id) ON DELETE RESTRICT,
            status TEXT NOT NULL DEFAULT 'active',
            provider TEXT,
            provider_customer_id TEXT,
            provider_subscription_id TEXT,
            current_period_end TIMESTAMPTZ,
            cancel_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_subscriptions_status CHECK
                (status IN ('trialing', 'active', 'past_due', 'canceled', 'expired'))
        )
        """
    )
    op.execute("CREATE INDEX ix_subscriptions_user_id ON subscriptions (user_id)")
    op.execute(
        """
        CREATE TABLE data_requests (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID REFERENCES users (id) ON DELETE SET NULL,
            type TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            requested_by TEXT,
            file_path TEXT,
            error TEXT,
            expires_at TIMESTAMPTZ,
            completed_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_data_requests_type CHECK (type IN ('export', 'delete')),
            CONSTRAINT ck_data_requests_status CHECK
                (status IN ('pending', 'processing', 'completed', 'failed', 'canceled'))
        )
        """
    )
    op.execute("CREATE INDEX idx_data_requests_user ON data_requests (user_id, created_at)")
    op.execute("CREATE INDEX IF NOT EXISTS idx_runs_status_started ON agent_runs (status, started_at)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_runs_status_started")
    op.execute("DROP TABLE IF EXISTS data_requests")
    op.execute("DROP TABLE IF EXISTS subscriptions")
    op.execute("DROP TABLE IF EXISTS platform_settings")
    op.execute("DROP TABLE IF EXISTS announcements")
