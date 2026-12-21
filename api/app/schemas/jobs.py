from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictJobModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class JobParseBody(StrictJobModel):
    raw_text: str | None = Field(default=None, min_length=30, max_length=40000)
    source_url: str | None = Field(default=None, min_length=8, max_length=2048)

    @model_validator(mode="after")
    def require_one_source(self) -> JobParseBody:
        if (self.raw_text is None) == (self.source_url is None):
            raise ValueError("raw_text 与 source_url 必须且只能提供一个")
        return self


class ParsedRequirement(StrictJobModel):
    text: str = Field(min_length=1, max_length=600)
    must_have: bool
    skill_tag: str = Field(min_length=1, max_length=80)
    type: str = Field(min_length=1, max_length=30)


EmploymentType = Literal[
    "campus", "full_time", "internship", "contract", "part_time", "unspecified"
]


class JobParseOutput(StrictJobModel):
    company: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=120)
    role_category: str = Field(min_length=1, max_length=50)
    employment_type: EmploymentType
    city: str | None = Field(default=None, max_length=60)
    salary_range: str | None = Field(default=None, max_length=60)
    parsed_requirements: list[ParsedRequirement] = Field(max_length=60)


class ManualJobBody(JobParseOutput):
    raw_text: str = Field(min_length=1, max_length=40000)
    role_category: str = Field(default="unspecified", min_length=1, max_length=50)
    employment_type: EmploymentType = "unspecified"
    parsed_requirements: list[ParsedRequirement] = Field(default_factory=list, max_length=60)


class JobPatchBody(StrictJobModel):
    company: str | None = Field(default=None, min_length=1, max_length=120)
    title: str | None = Field(default=None, min_length=1, max_length=120)
    role_category: str | None = Field(default=None, min_length=1, max_length=50)
    employment_type: EmploymentType | None = None
    city: str | None = Field(default=None, max_length=60)
    salary_range: str | None = Field(default=None, max_length=60)
    parsed_requirements: list[ParsedRequirement] | None = Field(default=None, max_length=60)

    @model_validator(mode="after")
    def require_patch_fields(self) -> JobPatchBody:
        if not self.model_fields_set:
            raise ValueError("至少提供一个要修改的字段")
        return self


class JobApplicationSummary(StrictJobModel):
    id: UUID
    stage: str
    resume_id: UUID | None
    deadline_at: datetime | None


class JobResponse(StrictJobModel):
    id: UUID
    company: str
    title: str
    role_category: str
    role_key: str | None
    employment_type: str
    city: str | None
    salary_range: str | None
    source_url: str | None
    raw_text: str
    parsed_requirements: list[ParsedRequirement]
    created_at: datetime
    updated_at: datetime
    applications: list[JobApplicationSummary] = Field(default_factory=list)
