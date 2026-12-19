"""SaaS accounts: user status, token version, plans, daily usage and admin notes.

Seeds the Free, Pro and Team plans and puts every existing user on Free.

Revision ID: 0013
Revises: 0012
"""

from __future__ import annotations

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

USER_COLUMNS = (
    "status TEXT NOT NULL DEFAULT 'active'",
    "token_version INTEGER NOT NULL DEFAULT 0",
    "plan_id UUID REFERENCES plans (id) ON DELETE SET NULL",
    "email_verified_at TIMESTAMPTZ",
    "last_login_at TIMESTAMPTZ",
    "last_seen_at TIMESTAMPTZ",
    "suspended_reason TEXT",
    "deleted_at TIMESTAMPTZ",
)


def upgrade() -> None:
    from app.db.seed_data import seed_plans

    op.execute(
        """
        CREATE TABLE plans (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            key TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            price_cents INTEGER NOT NULL DEFAULT 0,
            currency TEXT NOT NULL DEFAULT 'usd',
            interval TEXT NOT NULL DEFAULT 'month',
            daily_token_limit INTEGER,
            max_projects INTEGER,
            max_runs_per_month INTEGER,
            features JSONB NOT NULL DEFAULT '{}'::jsonb,
            is_active BOOLEAN NOT NULL DEFAULT true,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_plans_interval CHECK (interval IN ('month', 'year', 'none'))
        )
        """
    )
    seed_plans(op.get_bind())
    for column in USER_COLUMNS:
        op.execute(f"ALTER TABLE users ADD COLUMN IF NOT EXISTS {column}")
    op.execute(
        "ALTER TABLE users ADD CONSTRAINT ck_users_status "
        "CHECK (status IN ('active', 'suspended', 'pending_deletion', 'deleted'))"
    )
    op.execute("UPDATE users SET plan_id = (SELECT id FROM plans WHERE key = 'free') WHERE plan_id IS NULL")
    op.execute("CREATE INDEX idx_users_status ON users (status)")
    op.execute("CREATE INDEX idx_users_created ON users (created_at)")
    op.execute("CREATE INDEX idx_users_email_lower ON users (lower(email))")
    op.execute(
        """
        CREATE TABLE usage_daily (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            day DATE NOT NULL,
            tokens_in INTEGER NOT NULL DEFAULT 0,
            tokens_out INTEGER NOT NULL DEFAULT 0,
            runs INTEGER NOT NULL DEFAULT 0,
            research_pages INTEGER NOT NULL DEFAULT 0,
            CONSTRAINT uq_usage_daily_user_day UNIQUE (user_id, day)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE user_notes (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            admin_id UUID REFERENCES admin_users (id) ON DELETE SET NULL,
            body TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX ix_user_notes_user_id ON user_notes (user_id)")
    # backfill usage from the runs already recorded (top-level runs; analysis children are
    # summed into their parent run, so parents are counted once and children skipped)
    op.execute(
        """
        INSERT INTO usage_daily (user_id, day, tokens_in, tokens_out, runs)
        SELECT p.user_id, (COALESCE(r.finished_at, r.started_at) AT TIME ZONE 'UTC')::date,
               SUM(COALESCE(r.tokens_in, 0)), SUM(COALESCE(r.tokens_out, 0)), COUNT(*)
        FROM agent_runs r JOIN projects p ON p.id = r.project_id
        WHERE r.parent_run_id IS NULL AND COALESCE(r.finished_at, r.started_at) IS NOT NULL
        GROUP BY 1, 2
        ON CONFLICT (user_id, day) DO NOTHING
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_notes")
    op.execute("DROP TABLE IF EXISTS usage_daily")
    op.execute("DROP INDEX IF EXISTS idx_users_email_lower")
    op.execute("DROP INDEX IF EXISTS idx_users_created")
    op.execute("DROP INDEX IF EXISTS idx_users_status")
    op.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS ck_users_status")
    for column in reversed(USER_COLUMNS):
        op.execute(f"ALTER TABLE users DROP COLUMN IF EXISTS {column.split(' ')[0]}")
    op.execute("DROP TABLE IF EXISTS plans")
