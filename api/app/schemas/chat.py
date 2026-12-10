from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class ChatThreadCreateBody(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    context_application_id: UUID | None = None


class ChatMessageCreateBody(BaseModel):
    content: str = Field(min_length=1, max_length=12_000)
    model: Literal["fast", "strong"] = "fast"
    referenced_doc_ids: list[UUID] = Field(default_factory=list, max_length=10)
    auto_retrieve: bool = False
    profile_id: str | None = Field(default=None, max_length=80)

    @field_validator("content")
    @classmethod
    def content_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message must contain visible text")
        return value.strip()
