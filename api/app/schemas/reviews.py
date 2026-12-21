from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.services.interview_engine.story_clarity import ClarityGrades, FollowupClarity


class ReviewModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AudioReviewUploadResponse(ReviewModel):
    session_id: UUID
    job_id: UUID


class PostInterviewChecklistBody(ReviewModel):
    asked_topics: list[str] = Field(min_length=1, max_length=40)
    notes: str = Field(default="", max_length=2000)


class SegmentAssignment(ReviewModel):
    id: int = Field(ge=1, strict=True)
    role: Literal["interviewer", "candidate", "followup", "ignore"]


class ConfirmedSegment(SegmentAssignment):
    """An optional exclusive Unicode offset within the original ASR segment."""

    end: int | None = Field(default=None, ge=1, strict=True)


class TranscriptConfirmation(ReviewModel):
    job_id: UUID
    assignments: list[ConfirmedSegment]


class AudioReviewSegmentation(ReviewModel):
    interviewer_speaker: str = Field(min_length=1, max_length=80)
    candidate_speaker: str = Field(min_length=1, max_length=80)
    assignments: list[SegmentAssignment] = Field(min_length=2)

    @model_validator(mode="after")
    def require_distinct_speakers(self) -> "AudioReviewSegmentation":
        if self.interviewer_speaker == self.candidate_speaker:
            raise ValueError("interviewer and candidate speakers must differ")
        return self


class AudioTurnAssessment(ReviewModel):
    turn_index: int = Field(ge=1, le=40)
    topic_key: str = Field(min_length=1, max_length=80)
    score: int = Field(ge=0, le=100)
    strengths: list[str] = Field(default_factory=list, max_length=6)
    blindspots: list[str] = Field(default_factory=list, max_length=6)
    reference_answer: str = Field(min_length=4, max_length=3000)
    # A short answer may have no usable quote. Validate evidence per turn.
    quote: str = Field(max_length=2000)
    followup_clarity: ClarityGrades = Field(default_factory=list)


class AudioReviewAssessment(ReviewModel):
    turns: list[AudioTurnAssessment] = Field(min_length=1, max_length=40)
    ability_scores: list[int] = Field(min_length=6, max_length=6)

    @model_validator(mode="after")
    def require_bounded_ability_scores(self) -> "AudioReviewAssessment":
        if any(score < 0 or score > 100 for score in self.ability_scores):
            raise ValueError("ability scores must be between 0 and 100")
        return self


class SpeechStats(ReviewModel):
    duration_min: float | None = Field(ge=0)
    words_per_min: int | None = Field(gt=0)
    followup_count: int = Field(ge=0)
    unavailable_reason: str | None = None


class TopicRadarItem(ReviewModel):
    turn_index: int = Field(ge=1)
    topic_key: str = Field(min_length=1, max_length=80)
    topic_label: str = Field(min_length=1, max_length=120)
    score: int = Field(ge=0, le=100)
    target_score: Literal[65] = 65
    passed: bool


BoundedScore = Annotated[int, Field(ge=0, le=100)]


class GeneralAbilities(ReviewModel):
    dimensions: list[str] = Field(min_length=6, max_length=6)
    current: list[BoundedScore | None] = Field(min_length=6, max_length=6)
    historical_avg: list[BoundedScore | None] = Field(min_length=6, max_length=6)
    evidence_turns: dict[str, list[int]] = Field(default_factory=dict)
    method: Literal["topic_mean", "audio_assessment", "unavailable"] | None = None


class MasteryTrendPoint(ReviewModel):
    date: str = Field(min_length=1, max_length=16)
    score: int = Field(ge=0, le=100)
    session_id: UUID | None = None
    completed_at: datetime | None = None


class MemoryUpdate(ReviewModel):
    topic_key: str = Field(min_length=1, max_length=80)
    topic_label: str = Field(min_length=1, max_length=120)
    before: str = Field(min_length=1, max_length=40)
    after: str = Field(min_length=1, max_length=40)
    delta_text: str = Field(min_length=1, max_length=240)


class AudioReviewTurnReport(ReviewModel):
    turn_index: int = Field(ge=1)
    topic_key: str = Field(min_length=1, max_length=80)
    topic_label: str = Field(min_length=1, max_length=120)
    score: int = Field(ge=0, le=100)
    question_text: str = Field(min_length=1, max_length=2000)
    followups: list[str] = Field(default_factory=list, max_length=12)
    answer_text: str = Field(min_length=1, max_length=30002)
    quote: str | None = Field(default=None, max_length=2000)
    quote_verified: bool
    strengths: list[str] = Field(default_factory=list, max_length=6)
    blindspots: list[str] = Field(default_factory=list, max_length=6)
    reference_answer: str = Field(min_length=1, max_length=3000)
    used_fallback: bool
    # Internal evidence for turn storage and memory. Keep the public report unchanged.
    followup_clarity: list[FollowupClarity] = Field(default_factory=list, exclude=True)


class AudioReviewReport(ReviewModel):
    overall_score: int = Field(ge=0, le=100)
    comparable_sessions: int = Field(default=0, ge=0, le=11)
    is_demo: bool = False
    previous_score: int | None = Field(default=None, ge=0, le=100)
    verdict: Literal["strong", "borderline", "needs_focus"]
    verdict_label: str = Field(min_length=1, max_length=160)
    speech_stats: SpeechStats
    topic_radar: list[TopicRadarItem] = Field(max_length=40)
    general_abilities: GeneralAbilities
    mastery_trend: list[MasteryTrendPoint] = Field(max_length=12)
    memory_updates: list[MemoryUpdate] = Field(max_length=40)
    turns: list[AudioReviewTurnReport] = Field(max_length=40)
