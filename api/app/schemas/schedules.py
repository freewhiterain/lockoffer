from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ScheduleType = Literal["written_test", "interview", "result_notice"]
ScheduleStatus = Literal["upcoming", "completed", "cancelled"]


class StrictScheduleModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ScheduleCreateBody(StrictScheduleModel):
    application_id: UUID | None = None
    title: str = Field(min_length=1, max_length=160)
    event_type: ScheduleType
    start_at: datetime
    end_at: datetime
    location_or_link: str | None = Field(default=None, max_length=1000)
    status: ScheduleStatus = "upcoming"
    force_overlap: bool = False

    @field_validator("start_at", "end_at")
    @classmethod
    def require_aware_times(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("时间必须包含时区")
        return value

    @model_validator(mode="after")
    def require_positive_interval(self) -> ScheduleCreateBody:
        if self.end_at <= self.start_at:
            raise ValueError("日程结束时间必须晚于开始时间")
        return self


class SchedulePatchBody(StrictScheduleModel):
    application_id: UUID | None = None
    title: str | None = Field(default=None, min_length=1, max_length=160)
    event_type: ScheduleType | None = None
    start_at: datetime | None = None
    end_at: datetime | None = None
    location_or_link: str | None = Field(default=None, max_length=1000)
    status: ScheduleStatus | None = None
    force_overlap: bool = False

    @model_validator(mode="after")
    def require_patch_fields(self) -> SchedulePatchBody:
        if not (self.model_fields_set - {"force_overlap"}):
            raise ValueError("至少提供一个要修改的字段")
        return self

    @field_validator("start_at", "end_at")
    @classmethod
    def require_aware_times(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("时间必须包含时区")
        return value
