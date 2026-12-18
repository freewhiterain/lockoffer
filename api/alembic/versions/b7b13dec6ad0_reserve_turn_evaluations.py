"""Allow a pending evaluation to release its database transaction."""

import sqlalchemy as sa

from alembic import op

revision = "b7b13dec6ad0"
down_revision = "b6933cbab089"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("interview_turns", sa.Column("evaluation_id", sa.Uuid(), nullable=True))
    op.add_column(
        "interview_turns",
        sa.Column("evaluation_expires_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("interview_turns", "evaluation_expires_at")
    op.drop_column("interview_turns", "evaluation_id")
