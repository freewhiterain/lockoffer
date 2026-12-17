"""Record private practice rotation separately from answer and memory evidence."""

import sqlalchemy as sa

from alembic import op

revision = "e52341c65ad6"
down_revision = "d3ab12b16a91"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("question_candidates", sa.Column("last_drawn_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("question_candidates", "last_drawn_at")
