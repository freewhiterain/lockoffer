from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictMemoryModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class MemoryObservationDraft(StrictMemoryModel):
    topic_key: str = Field(min_length=3, max_length=80)
    observation_type: Literal[
        "answer_eval", "resume_claim", "jd_requirement", "experience_clarity"
    ]
    score_normalized: float | None = Field(default=None, ge=0.0, le=1.0)
    difficulty_level: int = Field(default=2, ge=1, le=3)
    weight_fraction: float = Field(default=1.0, gt=0.0, le=1.0)
    quote: str = Field(min_length=4, max_length=2000)

    @field_validator("score_normalized", "weight_fraction")
    @classmethod
    def reject_non_finite_numbers(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("observation values must be finite")
        return value


class MemoryObservationBatch(StrictMemoryModel):
    observations: list[MemoryObservationDraft] = Field(default_factory=list, max_length=40)
