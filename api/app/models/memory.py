from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class MemorySource(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "memory_sources"

    source_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(String(30), nullable=False)
    ref_id: Mapped[UUID] = mapped_column(nullable=False, index=True)
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    reliability: Mapped[float] = mapped_column(Float, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    content_text: Mapped[str] = mapped_column(Text, nullable=False)
    is_superseded: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default=text("false")
    )


class MemoryObservation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "memory_observations"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    source_id: Mapped[UUID] = mapped_column(
        ForeignKey("memory_sources.id", ondelete="CASCADE"), nullable=False
    )
    source_order: Mapped[int | None] = mapped_column(Integer, nullable=True)
    input_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    observer_version: Mapped[str] = mapped_column(String(20), nullable=False)
    topic_key: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    topic_label: Mapped[str] = mapped_column(String(80), nullable=False)
    domain_group: Mapped[str] = mapped_column(String(60), nullable=False)
    observation_type: Mapped[str] = mapped_column(String(30), nullable=False)
    score_normalized: Mapped[float | None] = mapped_column(Float, nullable=True)
    difficulty_level: Mapped[int] = mapped_column(
        Integer, nullable=False, default=2, server_default=text("2")
    )
    weight_fraction: Mapped[float] = mapped_column(
        Float, nullable=False, default=1.0, server_default=text("1.0")
    )
    quote: Mapped[str] = mapped_column(Text, nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KnowledgeState(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "knowledge_states"
    __table_args__ = (UniqueConstraint("user_id", "topic_key"),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    topic_key: Mapped[str] = mapped_column(String(80), nullable=False)
    topic_label: Mapped[str] = mapped_column(String(80), nullable=False)
    domain_group: Mapped[str] = mapped_column(String(60), nullable=False)
    mu: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default=text("0.0")
    )
    variance: Mapped[float] = mapped_column(
        Float, nullable=False, default=1.0, server_default=text("1.0")
    )
    stability_days: Mapped[float] = mapped_column(
        Float, nullable=False, default=90.0, server_default=text("90.0")
    )
    mastery_score: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    prob_below_threshold: Mapped[float] = mapped_column(Float, nullable=False)
    direct_question_count_180d: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default=text("0")
    )
    spans_multiple_days: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    last_assessed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    next_review_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class KnowledgeEdge(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "knowledge_edges"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    source_key: Mapped[str] = mapped_column(String(80), nullable=False)
    target_key: Mapped[str] = mapped_column(String(80), nullable=False)
    edge_type: Mapped[str] = mapped_column(String(30), nullable=False)
    weight: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.5, server_default=text("0.5")
    )


class MemoryIssue(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "memory_issues"

    issue_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    issue_type: Mapped[str] = mapped_column(String(30), nullable=False)
    topic_key: Mapped[str] = mapped_column(String(80), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    evidence_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
