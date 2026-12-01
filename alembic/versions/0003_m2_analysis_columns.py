"""analysis preferred skills, requirement evidence, run id index

Revision ID: 0003_m2_analysis_cols
Revises: 0002_analysis_run_id
Create Date: 2026-11-28
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003_m2_analysis_cols"
down_revision = "0002_analysis_run_id"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ai_analyses",
        sa.Column("preferred_skills", postgresql.JSONB(), nullable=True),
    )
    op.add_column(
        "ai_analyses",
        sa.Column("requirement_evidence", postgresql.JSONB(), nullable=True),
    )
    op.create_index(
        "ix_ai_analyses_pipeline_run_id", "ai_analyses", ["pipeline_run_id"]
    )
    op.create_index(
        "uq_pipeline_runs_one_active",
        "pipeline_runs",
        ["application_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('PENDING', 'RUNNING')"),
    )


def downgrade() -> None:
    op.drop_index("uq_pipeline_runs_one_active", table_name="pipeline_runs")
    op.drop_index("ix_ai_analyses_pipeline_run_id", table_name="ai_analyses")
    op.drop_column("ai_analyses", "requirement_evidence")
    op.drop_column("ai_analyses", "preferred_skills")
