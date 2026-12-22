from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.resume import ResumeContent


class StrictAiModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ResumeAiReviewBody(StrictAiModel):
    mode: Literal["one_issue", "full_review", "rewrite_bullet"] = "one_issue"
    section_path: str | None = Field(default=None, max_length=120)
    instruction: str = Field(default="", max_length=1200)
    style: Literal["star", "concise", "polish"] = "polish"
    ref_doc_ids: list[UUID] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def rewrite_requires_path(self) -> ResumeAiReviewBody:
        if self.mode == "rewrite_bullet" and not self.section_path:
            raise ValueError("rewrite_bullet 模式需要 section_path")
        return self


class ResumeAiSuggestionDraft(StrictAiModel):
    section_path: str = Field(min_length=1, max_length=120)
    suggestion_type: Literal["rewrite", "metric_missing", "clarification", "jd_match"]
    original_text: str = Field(min_length=1, max_length=1600)
    suggested_text: str = Field(min_length=1, max_length=2000)
    reason: str = Field(min_length=1, max_length=1200)
    evidence_quote: str = Field(min_length=1, max_length=1600)


class ResumeAiReviewOutput(StrictAiModel):
    summary_note: str = Field(default="", max_length=1200)
    suggestions: list[ResumeAiSuggestionDraft] = Field(default_factory=list, max_length=20)


class JdMatchBody(StrictAiModel):
    job_id: UUID | None = None
    raw_jd_text: str | None = Field(default=None, min_length=30, max_length=40000)

    @model_validator(mode="after")
    def require_exactly_one_source(self) -> JdMatchBody:
        if (self.job_id is None) == (self.raw_jd_text is None):
            raise ValueError("job_id 与 raw_jd_text 必须且只能提供一个")
        return self


class JdDecision(StrictAiModel):
    requirement_id: int = Field(strict=True, ge=1)
    status: Literal["matched", "needs_clarification", "real_gap", "uncertain"]
    evidence_id: int | None = Field(default=None, strict=True, ge=1)
    quote: str = Field(default="", max_length=1600)
    reason: str = Field(default="", max_length=1200)
    suggested_rewrite: str = Field(default="", max_length=2000)


class JdDecisions(StrictAiModel):
    decisions: list[JdDecision] = Field(max_length=80)


class JdUnresolvedItem(StrictAiModel):
    jd_requirement: str = Field(min_length=1, max_length=600)
    reason: str = Field(min_length=1, max_length=300)


class JdMatchedItem(StrictAiModel):
    section_label: str = Field(min_length=1, max_length=320)
    jd_requirement: str = Field(min_length=1, max_length=600)
    resume_evidence: str = Field(min_length=1, max_length=1600)
    section_path: str = Field(min_length=1, max_length=120)


class JdClarificationItem(StrictAiModel):
    section_label: str = Field(min_length=1, max_length=320)
    jd_requirement: str = Field(min_length=1, max_length=600)
    current_resume_text: str = Field(min_length=1, max_length=1600)
    section_path: str = Field(min_length=1, max_length=120)
    suggested_rewrite: str | None = Field(default=None, min_length=1, max_length=1600)
    reason: str = Field(min_length=1, max_length=1200)
    evidence_quote: str = Field(min_length=1, max_length=1600)


class JdRealGapItem(StrictAiModel):
    jd_requirement: str = Field(min_length=1, max_length=600)
    topic_key: str | None = Field(default=None, min_length=3, max_length=80)
    advice: str = Field(min_length=1, max_length=1200)


class JdMatchOutput(StrictAiModel):
    unresolved: list[JdUnresolvedItem] = Field(default_factory=list, max_length=40)
    summary_note: str = Field(default="", max_length=1200)
    matched: list[JdMatchedItem] = Field(default_factory=list, max_length=40)
    needs_clarification: list[JdClarificationItem] = Field(default_factory=list, max_length=40)
    real_gaps: list[JdRealGapItem] = Field(default_factory=list, max_length=40)


class ResumeAiDecisionBody(StrictAiModel):
    action: Literal["accept", "reject"]
    edited_text: str | None = Field(default=None, max_length=2000)


class JdPrepareBody(StrictAiModel):
    job_id: UUID | None = None
    jd_requirement: str = Field(min_length=1, max_length=600)
    topic_key: str = Field(min_length=3, max_length=80)


class PreviousClarification(JdClarificationItem):
    # A copy gets its own pending suggestions. Never import IDs from the original.
    suggestion_id: UUID | None = Field(default=None, exclude=True)


class PreviousMatch(JdMatchOutput):
    copy_proof: str = Field(pattern=r"^[0-9]{1,12}\.[0-9a-f]{64}$")
    needs_clarification: list[PreviousClarification] = Field(max_length=40)


class CreateTailoredCopyBody(StrictAiModel):
    job_id: UUID
    previous_match: PreviousMatch | None = None


class ImportedResumeContent(StrictAiModel):
    content_json: ResumeContent
