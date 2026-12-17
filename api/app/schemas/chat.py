import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.question_search import QuestionDiscovery


class ChatThreadCreateBody(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    context_application_id: UUID | None = None


class ChatMessageCreateBody(BaseModel):
    content: str = Field(min_length=1, max_length=12_000)
    model: Literal["fast", "strong"] = "fast"
    referenced_doc_ids: list[UUID] = Field(default_factory=list, max_length=10)
    auto_retrieve: bool = False
    profile_id: str | None = Field(default=None, max_length=80)
    question_search: QuestionDiscovery | None = None

    @field_validator("content")
    @classmethod
    def content_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message must contain visible text")
        return value.strip()

    @model_validator(mode="after")
    def parse_search_command(self) -> "ChatMessageCreateBody":
        if self.content.startswith(("/联网找题", "/找题")):
            command = re.fullmatch(r"/(联网找题|找题)[ \t]+([^\r\n]+)", self.content)
            if command is None or self.question_search is not None:
                raise ValueError("请在找题指令后填写一个公开岗位名称")
            self.question_search = QuestionDiscovery(
                role_title=command[2], allow_web=command[1] == "联网找题"
            )
        if self.question_search and self.referenced_doc_ids:
            raise ValueError("按岗位找题与指定资料问答请分开发送")
        return self
