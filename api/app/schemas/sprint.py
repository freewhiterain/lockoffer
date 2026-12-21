from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class StrictSprintModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SprintQuestion(StrictSprintModel):
    topic_key: str = Field(min_length=3, max_length=80)
    topic_label: str = Field(min_length=1, max_length=80)
    question_text: str = Field(min_length=20, max_length=160)
    answer_skeleton: list[str] = Field(min_length=3, max_length=3)
    basis: str = Field(default="基础练习", min_length=1, max_length=24)
    resume_evidence: str | None = Field(default=None, max_length=330)


class SprintRescueCard(StrictSprintModel):
    topic_key: str = Field(min_length=3, max_length=80)
    topic_label: str = Field(min_length=1, max_length=80)
    status: str = Field(min_length=1, max_length=24)
    severity: str = Field(min_length=1, max_length=24)
    tips: list[str] = Field(min_length=3, max_length=3)


class SprintPackContent(StrictSprintModel):
    job_revision: str | None = Field(default=None, exclude=True)
    application_id: UUID
    resume_revision_id: UUID | None
    resume_version: int | None
    company: str = Field(min_length=1, max_length=120)
    job_title: str = Field(min_length=1, max_length=120)
    generated_at: datetime
    hours_until_interview: int | None = Field(default=None, ge=0)
    top_questions: list[SprintQuestion] = Field(max_length=5)
    rescue_cards: list[SprintRescueCard] = Field(max_length=12)
    resume_metrics: list[str] = Field(max_length=20)
    reverse_questions: list[str] = Field(min_length=3, max_length=3)


class SprintPackResponse(StrictSprintModel):
    id: UUID
    application_id: UUID
    content: SprintPackContent
    created_at: datetime
    updated_at: datetime
