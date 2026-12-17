"""Support stable history pages and recent-message lookups within a thread."""

from alembic import op

revision = "52a3adfd73d0"
down_revision = "2e5b0f3cd047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_chat_messages_history", "chat_messages", ["thread_id", "created_at", "id"])


def downgrade() -> None:
    op.drop_index("ix_chat_messages_history", table_name="chat_messages")
