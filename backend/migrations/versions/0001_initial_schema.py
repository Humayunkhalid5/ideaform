"""Initial schema: users, projects, research, evaluations, artifacts, scraper.

Frozen DDL. This revision used to emit ``Base.metadata.create_all`` for its tables, which
made it pick up every column later added to the models (and break once a model gained a
foreign key to a table created by a later revision). The statements below are exactly what
that call produced for the models as of revision 0010, so an empty database still ends up
with the same schema; later revisions keep their ``IF NOT EXISTS`` guards.

Revision ID: 0001
Revises:
"""

from __future__ import annotations

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

# Indexes that need expressions SQLAlchemy cannot infer from the model columns.
EXTRA_DDL = (
    "CREATE INDEX IF NOT EXISTS idx_sources_kb_category ON research_sources (kb, category)",
    "CREATE INDEX IF NOT EXISTS idx_sources_kb ON research_sources (kb)",
    "CREATE INDEX IF NOT EXISTS idx_sources_project ON research_sources (project_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_sources_hash_scope "
    "ON research_sources (content_hash, COALESCE(project_id, '00000000-0000-0000-0000-000000000000'))",
    "CREATE INDEX IF NOT EXISTS idx_chunks_tsv ON research_chunks USING GIN (tsv)",
    "CREATE INDEX IF NOT EXISTS idx_chunks_scope ON research_chunks (kb, project_id, user_id)",
    "CREATE INDEX IF NOT EXISTS idx_runs_project ON agent_runs (project_id)",
    "CREATE INDEX IF NOT EXISTS idx_artifacts_version ON project_artifacts (version_id, artifact_type)",
    "CREATE INDEX IF NOT EXISTS idx_scrape_jobs_project ON scrape_jobs (project_id)",
    "CREATE INDEX IF NOT EXISTS idx_crawl_domain ON crawl_pages (domain, fetched_at)",
    "CREATE INDEX IF NOT EXISTS idx_crawl_hash ON crawl_pages (content_hash)",
    "CREATE INDEX IF NOT EXISTS idx_crawl_discovery ON crawl_pages (discovery_source)",
)


TABLES_DDL = (
    """
CREATE TABLE users (
    email TEXT NOT NULL, 
    password_hash TEXT NOT NULL, 
    full_name TEXT, 
    daily_token_limit INTEGER, 
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id)
)
""",
    """
CREATE UNIQUE INDEX ix_users_email ON users (email)
""",
    """
CREATE TABLE projects (
    user_id UUID NOT NULL, 
    title TEXT NOT NULL, 
    category TEXT NOT NULL, 
    help_level TEXT NOT NULL, 
    status TEXT NOT NULL, 
    expertise TEXT DEFAULT 'technical' NOT NULL, 
    location TEXT, 
    areas JSONB, 
    current_version_id UUID, 
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_projects_category CHECK (category IN ('business', 'software', 'technology')), 
    CONSTRAINT ck_projects_help_level CHECK (help_level IN ('evaluate', 'research', 'blueprint', 'everything')), 
    CONSTRAINT ck_projects_status CHECK (status IN ('draft', 'analysing', 'ready', 'failed', 'archived')), 
    CONSTRAINT ck_projects_expertise CHECK (expertise IN ('non_technical', 'technical')), 
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
)
""",
    """
CREATE INDEX ix_projects_user_id ON projects (user_id)
""",
    """
CREATE TABLE project_versions (
    project_id UUID NOT NULL, 
    version_no INTEGER NOT NULL, 
    idea_text TEXT NOT NULL, 
    structured_idea JSONB, 
    change_summary TEXT, 
    parent_version_id UUID, 
    spec_changed_at TIMESTAMP WITH TIME ZONE, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_version_number UNIQUE (project_id, version_no), 
    FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE, 
    FOREIGN KEY(parent_version_id) REFERENCES project_versions (id) ON DELETE SET NULL
)
""",
    """
CREATE TABLE research_sources (
    kb TEXT NOT NULL, 
    user_id UUID, 
    project_id UUID, 
    url TEXT, 
    title TEXT, 
    publisher TEXT, 
    source_type TEXT, 
    published_at DATE, 
    retrieved_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    licence_note TEXT, 
    attribution TEXT, 
    restricted BOOLEAN DEFAULT false NOT NULL, 
    adapter TEXT, 
    content_hash TEXT, 
    category TEXT, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_sources_scope CHECK ((kb = 'C' AND user_id IS NOT NULL AND project_id IS NOT NULL) OR (kb IN ('A','B'))), 
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE, 
    FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE
)
""",
    """
CREATE TABLE agent_runs (
    project_id UUID NOT NULL, 
    version_id UUID, 
    agent_name TEXT NOT NULL, 
    status TEXT NOT NULL, 
    input_ref JSONB, 
    output_ref JSONB, 
    model_name TEXT, 
    prompt_version TEXT, 
    tokens_in INTEGER, 
    tokens_out INTEGER, 
    error_message TEXT, 
    started_at TIMESTAMP WITH TIME ZONE, 
    finished_at TIMESTAMP WITH TIME ZONE, 
    parent_run_id UUID, 
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_runs_status CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'retrying')), 
    FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE, 
    FOREIGN KEY(version_id) REFERENCES project_versions (id) ON DELETE CASCADE, 
    FOREIGN KEY(parent_run_id) REFERENCES agent_runs (id) ON DELETE CASCADE
)
""",
    """
CREATE INDEX ix_agent_runs_parent_run_id ON agent_runs (parent_run_id)
""",
    """
CREATE TABLE evaluations (
    version_id UUID NOT NULL, 
    summary TEXT, 
    risks JSONB, 
    devils_advocate TEXT, 
    improvements JSONB, 
    disclaimer TEXT DEFAULT 'Scores are estimates based on retrieved evidence, not predictions of success.', 
    run_id UUID, 
    overall_score INTEGER, 
    critique JSONB, 
    alternatives JSONB, 
    business_model JSONB, 
    evidence JSONB, 
    notices JSONB, 
    baseline_evaluation_id UUID, 
    model_name TEXT, 
    prompt_version TEXT, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(version_id) REFERENCES project_versions (id) ON DELETE CASCADE, 
    FOREIGN KEY(baseline_evaluation_id) REFERENCES evaluations (id) ON DELETE SET NULL
)
""",
    """
CREATE TABLE project_requirements (
    version_id UUID NOT NULL, 
    req_type TEXT NOT NULL, 
    description TEXT NOT NULL, 
    priority TEXT, 
    source TEXT, 
    confirmed BOOLEAN DEFAULT false NOT NULL, 
    rationale TEXT, 
    evidence JSONB, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_requirements_type CHECK (req_type IN ('functional', 'non_functional', 'constraint', 'assumption')), 
    CONSTRAINT ck_requirements_priority CHECK (priority IS NULL OR priority IN ('must', 'should', 'could')), 
    CONSTRAINT ck_requirements_source CHECK (source IS NULL OR source IN ('extracted', 'user', 'ai_suggestion', 'research')), 
    FOREIGN KEY(version_id) REFERENCES project_versions (id) ON DELETE CASCADE
)
""",
    """
CREATE TABLE project_feedback (
    project_id UUID NOT NULL, 
    version_id UUID, 
    target_type TEXT NOT NULL, 
    target_id UUID, 
    decision TEXT, 
    comment TEXT, 
    rating INTEGER, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_feedback_decision CHECK (decision IS NULL OR decision IN ('accepted','rejected','edited')), 
    CONSTRAINT ck_feedback_rating CHECK (rating IS NULL OR rating BETWEEN 1 AND 5), 
    FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE, 
    FOREIGN KEY(version_id) REFERENCES project_versions (id) ON DELETE CASCADE
)
""",
    """
CREATE TABLE research_chunks (
    source_id UUID NOT NULL, 
    kb TEXT NOT NULL, 
    user_id UUID, 
    project_id UUID, 
    chunk_index INTEGER NOT NULL, 
    content TEXT NOT NULL, 
    token_count INTEGER, 
    tsv TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', content)) STORED, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(source_id) REFERENCES research_sources (id) ON DELETE CASCADE
)
""",
    """
CREATE TABLE project_artifacts (
    version_id UUID NOT NULL, 
    artifact_type TEXT NOT NULL, 
    format TEXT NOT NULL, 
    content TEXT NOT NULL, 
    artifact_version INTEGER NOT NULL, 
    edited_by_user BOOLEAN DEFAULT false NOT NULL, 
    run_id UUID, 
    data JSONB, 
    instructions TEXT, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_artifacts_type CHECK (artifact_type IN ('prd', 'architecture', 'database_schema', 'api_spec', 'ui_ux', 'business_model', 'roadmap', 'launch_plan', 'feasibility_report', 'diagram')), 
    CONSTRAINT ck_artifacts_format CHECK (format IN ('markdown', 'mermaid', 'json', 'pdf')), 
    FOREIGN KEY(version_id) REFERENCES project_versions (id) ON DELETE CASCADE, 
    FOREIGN KEY(run_id) REFERENCES agent_runs (id) ON DELETE SET NULL
)
""",
    """
CREATE TABLE evaluation_dimensions (
    evaluation_id UUID NOT NULL, 
    dimension TEXT NOT NULL, 
    score INTEGER NOT NULL, 
    confidence TEXT NOT NULL, 
    explanation TEXT NOT NULL, 
    assumptions JSONB, 
    recommendations JSONB, 
    claims JSONB, 
    evidence_ids JSONB, 
    previous_score INTEGER, 
    change_reason TEXT, 
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_dimension_name CHECK (dimension IN ('technical_feasibility', 'market_opportunity', 'competition', 'business_model', 'resource_requirements', 'execution_complexity')), 
    CONSTRAINT ck_dimension_score CHECK (score BETWEEN 0 AND 100), 
    CONSTRAINT ck_dimension_confidence CHECK (confidence IN ('low','medium','high')), 
    CONSTRAINT uq_evaluation_dimension UNIQUE (evaluation_id, dimension), 
    FOREIGN KEY(evaluation_id) REFERENCES evaluations (id) ON DELETE CASCADE
)
""",
    """
CREATE TABLE competitors (
    version_id UUID NOT NULL, 
    name TEXT NOT NULL, 
    website TEXT, 
    description TEXT, 
    target_customers TEXT, 
    pricing TEXT, 
    strengths JSONB, 
    weaknesses JSONB, 
    differentiation_opportunity TEXT, 
    source_id UUID, 
    evaluation_id UUID, 
    source_url TEXT, 
    evidence_ids JSONB, 
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(version_id) REFERENCES project_versions (id) ON DELETE CASCADE, 
    FOREIGN KEY(source_id) REFERENCES research_sources (id) ON DELETE SET NULL, 
    FOREIGN KEY(evaluation_id) REFERENCES evaluations (id) ON DELETE CASCADE
)
""",
    """
CREATE TABLE scrape_jobs (
    project_id UUID, 
    run_id UUID, 
    adapter TEXT NOT NULL, 
    seed_urls JSONB, 
    status TEXT NOT NULL, 
    pages_requested INTEGER, 
    pages_fetched INTEGER, 
    pages_skipped_robots INTEGER, 
    pages_rejected INTEGER, 
    token_budget INTEGER, 
    error_message TEXT, 
    started_at TIMESTAMP WITH TIME ZONE, 
    finished_at TIMESTAMP WITH TIME ZONE, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_scrape_jobs_status CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')), 
    FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE, 
    FOREIGN KEY(run_id) REFERENCES agent_runs (id) ON DELETE SET NULL
)
""",
    """
CREATE TABLE evaluation_evidence (
    dimension_id UUID NOT NULL, 
    chunk_id UUID NOT NULL, 
    claim_label TEXT NOT NULL, 
    PRIMARY KEY (dimension_id, chunk_id), 
    CONSTRAINT ck_evidence_claim CHECK (claim_label IN ('verified_fact', 'assumption', 'ai_suggestion')), 
    FOREIGN KEY(dimension_id) REFERENCES evaluation_dimensions (id) ON DELETE CASCADE, 
    FOREIGN KEY(chunk_id) REFERENCES research_chunks (id) ON DELETE CASCADE
)
""",
    """
CREATE TABLE crawl_pages (
    job_id UUID NOT NULL, 
    url TEXT NOT NULL, 
    final_url TEXT, 
    domain TEXT NOT NULL, 
    http_status INTEGER, 
    robots_allowed BOOLEAN DEFAULT false NOT NULL, 
    skip_reason TEXT, 
    content_type TEXT, 
    fetch_ms INTEGER, 
    rendered BOOLEAN DEFAULT false NOT NULL, 
    discovery_source TEXT, 
    content_hash TEXT, 
    source_id UUID, 
    error_message TEXT, 
    fetched_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_crawl_job_url UNIQUE (job_id, url), 
    FOREIGN KEY(job_id) REFERENCES scrape_jobs (id) ON DELETE CASCADE, 
    FOREIGN KEY(source_id) REFERENCES research_sources (id) ON DELETE SET NULL
)
""",
    """
ALTER TABLE projects ADD CONSTRAINT fk_current_version FOREIGN KEY(current_version_id) REFERENCES project_versions (id) ON DELETE SET NULL
""",
)

EMBEDDINGS_VECTOR_DDL = """
CREATE TABLE embeddings (
    chunk_id UUID NOT NULL, 
    model_name TEXT NOT NULL, 
    embedding VECTOR(384) NOT NULL, 
    PRIMARY KEY (chunk_id), 
    FOREIGN KEY(chunk_id) REFERENCES research_chunks (id) ON DELETE CASCADE
)
"""

HNSW_INDEX = (
    "CREATE INDEX IF NOT EXISTS idx_embeddings_hnsw "
    "ON embeddings USING hnsw (embedding vector_cosine_ops)"
)

# Used only when the server has no pgvector build (e.g. a stock Windows PostgreSQL).
# ``scripts/enable_pgvector.py`` converts the column to VECTOR(384) once the
# extension is installed; nothing else in Phase 1 reads this table.
EMBEDDINGS_FALLBACK_DDL = """
CREATE TABLE IF NOT EXISTS embeddings (
    chunk_id UUID PRIMARY KEY REFERENCES research_chunks (id) ON DELETE CASCADE,
    model_name TEXT NOT NULL,
    embedding REAL[] NOT NULL
)
"""


def _vector_available(bind) -> bool:
    return bool(
        bind.exec_driver_sql(
            "SELECT 1 FROM pg_available_extensions WHERE name = 'vector'"
        ).scalar()
    )


# reverse creation order; projects <-> project_versions reference each other, hence CASCADE
DROP_ORDER = ['crawl_pages', 'evaluation_evidence', 'scrape_jobs', 'competitors', 'evaluation_dimensions', 'project_artifacts', 'research_chunks', 'project_feedback', 'project_requirements', 'evaluations', 'agent_runs', 'research_sources', 'project_versions', 'projects', 'users']


def upgrade() -> None:
    bind = op.get_bind()
    has_vector = _vector_available(bind)

    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
    for statement in TABLES_DDL:
        op.execute(statement)
    if has_vector:
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
        op.execute(EMBEDDINGS_VECTOR_DDL)
    else:
        op.execute(EMBEDDINGS_FALLBACK_DDL)

    for statement in EXTRA_DDL:
        op.execute(statement)
    if has_vector:
        op.execute(HNSW_INDEX)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS embeddings CASCADE")
    for table in DROP_ORDER:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
