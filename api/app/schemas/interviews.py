from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictInterviewModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class InterviewSessionCreateBody(StrictInterviewModel):
    application_id: UUID | None = None
    resume_id: UUID | None = None
    interview_type: Literal["tech_1", "tech_2", "comprehensive", "hr"] = "tech_1"
    mode: Literal["text", "voice"] = "text"
    total_questions: int = Field(default=6, ge=1, le=12)
    days_until_interview: int | None = Field(default=None, ge=0, le=3650)


class InterviewAnswerBody(StrictInterviewModel):
    answer_text: str = Field(min_length=1, max_length=10000)

    @field_validator("answer_text")
    @classmethod
    def require_non_blank_answer(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("回答不能为空")
        return value.strip()
