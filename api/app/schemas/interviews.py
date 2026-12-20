from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictInterviewModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class InterviewSessionCreateBody(StrictInterviewModel):
    application_id: UUID | None = None
    resume_id: UUID | None = None
    interview_type: Literal["tech_1", "tech_2", "comprehensive", "hr"] = "tech_1"
    mode: Literal["text", "voice"] = "text"
    # A one-time playback hint must not be copied into reusable practice actions.
    prepare_read_aloud: bool = Field(default=False, strict=True, exclude=True)
    role_category: (
        Literal["frontend", "backend", "algorithm", "data", "pm", "ops", "design", "behavior"]
        | None
    ) = Field(default=None, description="本场练习方向，优先于关联岗位和个人求职方向")
    focus_topic_keys: list[Annotated[str, Field(min_length=3, max_length=80)]] = Field(
        default_factory=list,
        max_length=12,
        description="按顺序指定不重复的考点，每个考点保留一道题，其余名额按轮次补齐",
    )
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


class InterviewTurnAnswerBody(InterviewAnswerBody):
    interaction_mode: Literal["text", "voice"] | None = None
    prepare_read_aloud: bool = Field(default=False, strict=True)
    expected_followup_index: int | None = Field(
        default=None, ge=0, le=2, description="当前回答的追问序号，原题为 0"
    )


class InterviewTurnSkipBody(StrictInterviewModel):
    expected_followup_index: int = Field(ge=0, le=2, strict=True)
