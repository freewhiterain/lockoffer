"""Share only explicitly opted-in votes, once per account and question."""

import sqlalchemy as sa

from alembic import op

revision = "f9b5d2316c04"
down_revision = "e52341c65ad6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("question_candidates", sa.Column("shared_at", sa.DateTime(timezone=True)))
    op.create_check_constraint(
        "shared_feedback", "question_candidates", "shared_at IS NULL OR feedback IS NOT NULL"
    )
    op.create_index(
        "uq_candidate_vote",
        "question_candidates",
        ["fingerprint", "user_id"],
        unique=True,
        postgresql_where=sa.text("shared_at IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_candidate_vote", table_name="question_candidates")
    op.drop_constraint("shared_feedback", "question_candidates", type_="check")
    op.drop_column("question_candidates", "shared_at")
