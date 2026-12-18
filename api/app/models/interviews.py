from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class InterviewSession(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "interview_sessions"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    session_kind: Mapped[str] = mapped_column(String(20), nullable=False)
    application_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("applications.id", ondelete="SET NULL"), nullable=True
    )
    job_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("job_descriptions.id", ondelete="SET NULL"), nullable=True
    )
    resume_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("resumes.id", ondelete="SET NULL"), nullable=True
    )
    interview_type: Mapped[str] = mapped_column(
        String(30), nullable=False, default="tech_1", server_default=text("'tech_1'")
    )
    days_until_interview: Mapped[int | None] = mapped_column(Integer, nullable=True)
    blueprint_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    audio_file_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    total_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    verdict: Mapped[str | None] = mapped_column(String(30), nullable=True)
    report_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    post_checklist: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # Keep historical rows with unknown dates intact. All new sessions start on creation.
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=lambda: datetime.now(UTC)
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @property
    def is_mock(self) -> bool:
        return self.session_kind in {"mock", "mock_interview"}

    @property
    def source_kind(self) -> str:
        return "mock_interview" if self.is_mock else self.session_kind


class InterviewTurn(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "interview_turns"

    session_id: Mapped[UUID] = mapped_column(
        ForeignKey("interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    turn_index: Mapped[int] = mapped_column(Integer, nullable=False)
    quota_type: Mapped[str] = mapped_column(String(20), nullable=False)
    topic_key: Mapped[str] = mapped_column(String(80), nullable=False)
    difficulty_level: Mapped[int] = mapped_column(Integer, nullable=False)
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    followups_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'")
    )
    answer_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    audio_duration_sec: Mapped[int | None] = mapped_column(Integer, nullable=True)
    evaluation_id: Mapped[UUID | None] = mapped_column(nullable=True)
    evaluation_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    evaluation_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    retry_question_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    retry_answer_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    retry_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retry_diff_summary: Mapped[str | None] = mapped_column(Text, nullable=True)


class SprintPack(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "sprint_packs"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    application_id: Mapped[UUID] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    content_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
