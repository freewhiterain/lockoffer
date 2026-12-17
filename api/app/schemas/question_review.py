"""Operator-authored input. No raw candidate can be promoted by id alone."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator

from app.providers.question_search import fingerprint, question_lines
from app.schemas.question_search import QuestionDiscovery
from app.services.memory_engine.taxonomy import TAXONOMY


class EditorialInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)


class Criterion(EditorialInput):
    point: str = Field(min_length=2, max_length=80)
    detail: str = Field(min_length=4, max_length=400)
    weight: int = Field(ge=1, le=99)


class Decision(EditorialInput):
    fingerprint: str = Field(pattern="^[a-f0-9]{64}$")
    reason: str = Field(min_length=4, max_length=400)


class Rejection(Decision):
    decision: Literal["reject"]


class Publication(Decision):
    role_title: str
    question_text: str = Field(min_length=12, max_length=120)
    reports_checked: bool = False

    @field_validator("role_title")
    @classmethod
    def public_role(cls, value: str) -> str:
        return QuestionDiscovery(role_title=value).role_title

    @model_validator(mode="after")
    def rewritten(self) -> Self:
        if fingerprint(self.question_text) == self.fingerprint:
            raise ValueError("请根据考点独立编写题目，不能沿用原文")
        if question_lines(self.question_text) != [self.question_text]:
            raise ValueError("请输入一条完整、无外链的面试问句")
        return self


class PracticePublication(Publication):
    decision: Literal["practice"]


class BankPublication(Publication):
    decision: Literal["approve"]
    topic_key: str
    difficulty_level: int = Field(ge=1, le=3)
    rubric: list[Criterion] = Field(min_length=2, max_length=8)
    reference_outline: str = Field(min_length=20, max_length=3000)

    @model_validator(mode="after")
    def verify_criteria(self) -> Self:
        if self.topic_key not in TAXONOMY:
            raise ValueError("未知考点，请使用受控考点或选择不计分的 practice")
        if len({p.point.casefold() for p in self.rubric}) != len(self.rubric):
            raise ValueError("采分点不能重复")
        if sum(p.weight for p in self.rubric) != 100:
            raise ValueError("采分点权重之和必须为 100")
        return self


ReviewRequest = Annotated[
    BankPublication | PracticePublication | Rejection, Field(discriminator="decision")
]
review_request = TypeAdapter(ReviewRequest)
