"""Preserve the order of assessments sharing one source timestamp."""

import sqlalchemy as sa

from alembic import op

revision = "49bad813c621"
down_revision = "ced1c9f6cb10"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The database insertion order does not establish the order of older answers.
    op.add_column("memory_observations", sa.Column("source_order", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("memory_observations", "source_order")
