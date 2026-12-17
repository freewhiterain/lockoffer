from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPrimaryKeyMixin


class QuestionCandidate(UUIDPrimaryKeyMixin, Base):
    """Private, unverified suggestions remain separate from the curated question bank."""

    __tablename__ = "question_candidates"
    __table_args__ = (
        UniqueConstraint("user_id", "role_key", "fingerprint"),
        CheckConstraint(
            "feedback IN ('useful', 'irrelevant', 'incorrect')",
            name="feedback",
        ),
        Index("idx_candidate_role_fetch", "user_id", "role_key", "fetched_at"),
        CheckConstraint("shared_at IS NULL OR feedback IS NOT NULL", name="shared_feedback"),
        Index(
            "uq_candidate_vote",
            "fingerprint",
            "user_id",
            unique=True,
            postgresql_where=text("shared_at IS NOT NULL"),
        ),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    role_key: Mapped[str] = mapped_column(String(64))
    fingerprint: Mapped[str] = mapped_column(String(64))
    question_text: Mapped[str] = mapped_column(String(180))
    source_title: Mapped[str] = mapped_column(String(180))
    source_url: Mapped[str] = mapped_column(String(2048))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_drawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    feedback: Mapped[str | None] = mapped_column(String(16))
    shared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
