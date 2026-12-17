"""Index unfinished work and stable per-user job pages."""

import sqlalchemy as sa

from alembic import op

revision = "6341acb5ae23"
down_revision = "52a3adfd73d0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_async_jobs_recovery",
        "async_jobs",
        ["id"],
        postgresql_where=sa.text("status IN ('pending', 'running')"),
    )
    op.create_index(
        "ix_job_descriptions_page",
        "job_descriptions",
        ["user_id", sa.text("created_at DESC"), "id"],
    )


def downgrade() -> None:
    op.drop_index("ix_job_descriptions_page", table_name="job_descriptions")
    op.drop_index("ix_async_jobs_recovery", table_name="async_jobs")
