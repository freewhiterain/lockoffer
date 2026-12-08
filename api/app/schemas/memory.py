from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class MemoryIssuePatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    status: Literal["dismissed"] | None = None
    correction_note: str | None = Field(default=None, min_length=1, max_length=1000)

    @field_validator("correction_note")
    @classmethod
    def require_non_blank_correction(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("correction_note cannot be blank")
        return value

    @model_validator(mode="after")
    def require_an_action(self) -> MemoryIssuePatchBody:
        if self.status is None and self.correction_note is None:
            raise ValueError("provide status or correction_note")
        return self


class MemoryIssueResponse(BaseModel):
    id: UUID
    issue_key: str
    issue_type: str
    topic_key: str
    title: str
    evidence_ids: list[str]
    severity: str
    status: str
    correction_note: str | None
    created_at: datetime
    updated_at: datetime


class MemorySourceResponse(BaseModel):
    id: UUID
    source_type: str
    ref_id: UUID
    version: int
    reliability: float
    occurred_at: datetime
    is_superseded: bool
    content_preview: str


class AsyncJobResponse(BaseModel):
    id: UUID
    job_type: str
    status: str
    progress: int
    result: dict[str, Any] | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime
