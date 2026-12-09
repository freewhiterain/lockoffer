"""add question_bank and public library visibility

Revision ID: a8c4e2f19b01
Revises: 3d20611d9086
Create Date: 2026-12-10 02:38:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "a8c4e2f19b01"
down_revision: str | Sequence[str] | None = "3d20611d9086"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "question_bank",
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("topic_key", sa.String(length=80), nullable=False),
        sa.Column("topic_label", sa.String(length=120), nullable=False),
        sa.Column("role_category", sa.String(length=40), nullable=False),
        sa.Column("domain_group", sa.String(length=60), nullable=False),
        sa.Column("difficulty_level", sa.Integer(), nullable=False),
        sa.Column("question_text", sa.Text(), nullable=False),
        sa.Column(
            "rubric_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "followups_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "reference_outline",
            sa.Text(),
            server_default=sa.text("''"),
            nullable=False,
        ),
        sa.Column(
            "common_pitfalls",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "company_tags",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "source_type",
            sa.String(length=40),
            server_default=sa.text("'gpt_refined'"),
            nullable=False,
        ),
        sa.Column(
            "source_refs",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("embedding", Vector(1024), nullable=False),
        sa.Column("tsv", postgresql.TSVECTOR(), nullable=False),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_question_bank")),
        sa.UniqueConstraint("fingerprint", name=op.f("uq_question_bank_fingerprint")),
    )
    op.create_index(
        op.f("ix_question_bank_fingerprint"), "question_bank", ["fingerprint"], unique=True
    )
    op.create_index(
        op.f("ix_question_bank_topic_key"), "question_bank", ["topic_key"], unique=False
    )
    op.create_index(
        op.f("ix_question_bank_role_category"), "question_bank", ["role_category"], unique=False
    )
    op.create_index(
        op.f("ix_question_bank_domain_group"), "question_bank", ["domain_group"], unique=False
    )
    op.create_index(
        op.f("ix_question_bank_difficulty_level"),
        "question_bank",
        ["difficulty_level"],
        unique=False,
    )
    op.create_index(
        "idx_question_bank_topic_diff",
        "question_bank",
        ["topic_key", "difficulty_level", "is_active"],
        unique=False,
    )
    op.create_index(
        "idx_question_bank_role_diff",
        "question_bank",
        ["role_category", "difficulty_level", "is_active"],
        unique=False,
    )
    op.create_index(
        "idx_question_bank_embedding",
        "question_bank",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )

    op.add_column(
        "library_documents",
        sa.Column(
            "visibility",
            sa.String(length=20),
            server_default=sa.text("'private'"),
            nullable=False,
        ),
    )
    op.alter_column("library_documents", "user_id", existing_type=postgresql.UUID(), nullable=True)
    op.create_index(
        op.f("ix_library_documents_visibility"),
        "library_documents",
        ["visibility"],
        unique=False,
    )

    op.add_column(
        "library_chunks",
        sa.Column(
            "visibility",
            sa.String(length=20),
            server_default=sa.text("'private'"),
            nullable=False,
        ),
    )
    op.alter_column("library_chunks", "user_id", existing_type=postgresql.UUID(), nullable=True)
    op.create_index(
        op.f("ix_library_chunks_visibility"),
        "library_chunks",
        ["visibility"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_library_chunks_visibility"), table_name="library_chunks")
    op.execute("DELETE FROM library_chunks WHERE user_id IS NULL")
    op.alter_column("library_chunks", "user_id", existing_type=postgresql.UUID(), nullable=False)
    op.drop_column("library_chunks", "visibility")

    op.drop_index(op.f("ix_library_documents_visibility"), table_name="library_documents")
    op.execute("DELETE FROM library_documents WHERE user_id IS NULL")
    op.alter_column("library_documents", "user_id", existing_type=postgresql.UUID(), nullable=False)
    op.drop_column("library_documents", "visibility")

    op.drop_index(
        "idx_question_bank_embedding",
        table_name="question_bank",
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.drop_index("idx_question_bank_role_diff", table_name="question_bank")
    op.drop_index("idx_question_bank_topic_diff", table_name="question_bank")
    op.drop_index(op.f("ix_question_bank_difficulty_level"), table_name="question_bank")
    op.drop_index(op.f("ix_question_bank_domain_group"), table_name="question_bank")
    op.drop_index(op.f("ix_question_bank_role_category"), table_name="question_bank")
    op.drop_index(op.f("ix_question_bank_topic_key"), table_name="question_bank")
    op.drop_index(op.f("ix_question_bank_fingerprint"), table_name="question_bank")
    op.drop_table("question_bank")
