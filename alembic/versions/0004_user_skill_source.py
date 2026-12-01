"""user_skills.source column (manual vs resume)

Revision ID: 0004_user_skill_source
Revises: 0003_m2_analysis_cols
Create Date: 2026-12-01
"""
import sqlalchemy as sa
from alembic import op

revision = "0004_user_skill_source"
down_revision = "0003_m2_analysis_cols"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "user_skills",
        sa.Column(
            "source",
            sa.String(length=10),
            nullable=False,
            server_default="manual",
        ),
    )
    op.create_check_constraint(
        "ck_user_skills_source",
        "user_skills",
        "source IN ('manual','resume')",
    )
    op.create_index(
        "uq_users_email_lower", "users", [sa.text("lower(email)")], unique=True
    )


def downgrade() -> None:
    op.drop_index("uq_users_email_lower", table_name="users")
    op.drop_constraint("ck_user_skills_source", "user_skills", type_="check")
    op.drop_column("user_skills", "source")
