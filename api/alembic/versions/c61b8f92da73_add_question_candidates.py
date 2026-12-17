"""Add private question candidates and per-user feedback."""

import sqlalchemy as sa

from alembic import op

revision = "c61b8f92da73"
down_revision = "a8c4e2f19b01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "question_candidates",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("role_key", sa.String(64), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("question_text", sa.String(180), nullable=False),
        sa.Column("source_title", sa.String(180), nullable=False),
        sa.Column("source_url", sa.String(2048), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("feedback", sa.String(16), nullable=True),
        sa.UniqueConstraint("user_id", "role_key", "fingerprint"),
        sa.CheckConstraint(
            "feedback IN ('useful', 'irrelevant', 'incorrect')",
            name="feedback",
        ),
    )
    op.create_index(
        "idx_candidate_role_fetch", "question_candidates", ["user_id", "role_key", "fetched_at"]
    )


def downgrade() -> None:
    op.drop_table("question_candidates")
