from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import Boolean, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class QuestionBankItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "question_bank"
    __table_args__ = (
        Index(
            "idx_question_bank_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index(
            "idx_question_bank_topic_diff",
            "topic_key",
            "difficulty_level",
            "is_active",
        ),
        Index(
            "idx_question_bank_role_diff",
            "role_category",
            "difficulty_level",
            "is_active",
        ),
    )

    fingerprint: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    topic_key: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    topic_label: Mapped[str] = mapped_column(String(120), nullable=False)
    role_category: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    domain_group: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    difficulty_level: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    rubric_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    followups_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    reference_outline: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    common_pitfalls: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    company_tags: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    source_type: Mapped[str] = mapped_column(
        String(40), nullable=False, default="gpt_refined", server_default=text("'gpt_refined'")
    )
    source_refs: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    embedding: Mapped[list[float]] = mapped_column(Vector(1024), nullable=False)
    tsv: Mapped[str] = mapped_column(TSVECTOR, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
