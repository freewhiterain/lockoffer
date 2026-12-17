"""Keep editorial decisions separate from account data and raw web results."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "2e5b0f3cd047"
down_revision = "f9b5d2316c04"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "question_reviews",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("fingerprint", sa.String(64), unique=True, nullable=False),
        sa.Column("decision", sa.String(12), nullable=False),
        sa.Column("reason", sa.String(400), nullable=False),
        sa.Column(
            "reviewed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("signals", JSONB(), nullable=False),
        sa.Column("role_key", sa.String(64)),
        sa.Column("bank_question_id", sa.Uuid(), sa.ForeignKey("question_bank.id"), unique=True),
        sa.Column("practice_text", sa.String(180)),
        sa.Column("published_fingerprint", sa.String(64), unique=True),
        sa.CheckConstraint(
            """(decision = 'reject' AND role_key IS NULL AND published_fingerprint IS NULL
         AND bank_question_id IS NULL AND practice_text IS NULL)
        OR (decision IN ('approve', 'practice') AND role_key IS NOT NULL
            AND published_fingerprint IS NOT NULL AND published_fingerprint <> fingerprint
            AND ((decision = 'approve' AND bank_question_id IS NOT NULL AND practice_text IS NULL)
              OR (decision = 'practice' AND bank_question_id IS NULL
                  AND practice_text IS NOT NULL)))""",
            name="publication",
        ),
    )
    op.create_index("ix_question_reviews_role_key", "question_reviews", ["role_key"])


def downgrade() -> None:
    op.drop_table("question_reviews")
