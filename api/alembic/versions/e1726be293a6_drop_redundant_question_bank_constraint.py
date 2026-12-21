"""Keep only the unique index on question_bank.fingerprint."""

from alembic import op

revision = "e1726be293a6"
down_revision = "71b4ca65d83e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("uq_question_bank_fingerprint", "question_bank", type_="unique")


def downgrade() -> None:
    op.create_unique_constraint("uq_question_bank_fingerprint", "question_bank", ["fingerprint"])
