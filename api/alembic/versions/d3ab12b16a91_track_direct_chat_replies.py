"""Identify direct chat replies without inferring actions from generated text."""

import sqlalchemy as sa

from alembic import op

revision = "d3ab12b16a91"
down_revision = "c61b8f92da73"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("chat_messages", sa.Column("reply_kind", sa.String(24), nullable=True))


def downgrade() -> None:
    op.drop_column("chat_messages", "reply_kind")
