"""Editorial decisions only. Pending votes remain revocable in the private store."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPrimaryKeyMixin


class QuestionReview(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "question_reviews"
    __table_args__ = (
        CheckConstraint(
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

    fingerprint: Mapped[str] = mapped_column(String(64), unique=True)
    decision: Mapped[str] = mapped_column(String(12))
    reason: Mapped[str] = mapped_column(String(400))
    reviewed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    signals: Mapped[dict] = mapped_column(JSONB)
    role_key: Mapped[str | None] = mapped_column(String(64), index=True)
    bank_question_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("question_bank.id"), unique=True
    )
    practice_text: Mapped[str | None] = mapped_column(String(180))
    published_fingerprint: Mapped[str | None] = mapped_column(String(64), unique=True)
