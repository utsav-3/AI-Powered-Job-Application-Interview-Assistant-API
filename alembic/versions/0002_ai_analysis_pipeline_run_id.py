"""link ai_analyses to pipeline_runs

Revision ID: 0002_analysis_run_id
Revises: 0001_baseline
Create Date: 2026-11-28
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002_analysis_run_id"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ai_analyses",
        sa.Column("pipeline_run_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_ai_analysis_pipeline_run",
        "ai_analyses",
        "pipeline_runs",
        ["pipeline_run_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_ai_analysis_pipeline_run", "ai_analyses", type_="foreignkey")
    op.drop_column("ai_analyses", "pipeline_run_id")
