from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ApplicationStage = Literal[
    "wishlist",
    "applied",
    "screening",
    "written_test",
    "interview_1",
    "interview_2",
    "interview_3",
    "hr",
    "offer",
    "rejected",
    "archived",
]


class StrictApplicationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ApplicationDetails(StrictApplicationModel):
    resume_id: UUID | None = None
    expected_resume_version: int | None = Field(
        default=None, ge=1, strict=True, description="用户明确确认的简历版本号。"
    )
    deadline_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def require_resume_selection(self) -> ApplicationDetails:
        if "expected_resume_version" in self.model_fields_set and (
            self.resume_id is None or self.expected_resume_version is None
        ):
            raise ValueError("确认简历版本时必须同时提供简历 ID 与版本号")
        return self

    @field_validator("deadline_at")
    @classmethod
    def require_aware_deadline(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("deadline_at must include a timezone")
        return value


class ApplicationCreateBody(ApplicationDetails):
    job_id: UUID
    stage: ApplicationStage = "wishlist"


class ApplicationMoveBody(StrictApplicationModel):
    target_stage: ApplicationStage
    target_order: int = Field(ge=0)


class ApplicationPatchBody(ApplicationDetails):
    @model_validator(mode="after")
    def require_patch_fields(self) -> ApplicationPatchBody:
        if not self.model_fields_set:
            raise ValueError("至少提供一个要修改的字段")
        return self
