from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from app.services.memory_engine.inferencer import InferenceObservation, InferenceState
from app.services.memory_engine.taxonomy import TAXONOMY

GateStatus = Literal["unassessed", "gap", "at_risk", "mastered", "proficient"]

_ASSESSMENT_SOURCES = frozenset({"real_interview", "mock_interview"})
_MINIMUM_DIRECT_WEIGHT = {True: 1.0, False: 2.0}
_THRESHOLD = 0.25
_MASTERY_THRESHOLD = 0.85
_CONFIDENCE_THRESHOLD = 0.70
_EVIDENCE_WINDOW = timedelta(days=180)


@dataclass(frozen=True, slots=True)
class GateResult:
    status: GateStatus
    probability_below_threshold: float
    probability_at_or_above_threshold: float
    probability_at_or_above_mastery: float
    direct_weight: float
    distinct_days: int
    minimum_direct_weight: float


def _standard_normal_cdf(value: float) -> float:
    return 0.5 * (1.0 + math.erf(value / math.sqrt(2.0)))


def apply_evidence_gate(
    *,
    topic_key: str,
    state: InferenceState,
    observations: list[InferenceObservation] | tuple[InferenceObservation, ...],
    as_of: datetime,
) -> GateResult:
    """Apply the direct-evidence gate before exposing a topic ability status."""
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    topic = TAXONOMY.get(topic_key)
    if topic is None:
        raise ValueError(f"unknown memory topic: {topic_key}")
    if not math.isfinite(state.mu):
        raise ValueError("state.mu must be finite")
    if not math.isfinite(state.variance) or state.variance < 0.0:
        raise ValueError("state.variance must be a finite non-negative value")

    cutoff = as_of - _EVIDENCE_WINDOW
    direct_observations = [
        observation
        for observation in observations
        if observation.topic_key == topic_key
        and observation.source_type in _ASSESSMENT_SOURCES
        and observation.observation_type == "answer_eval"
        and cutoff <= observation.observed_at <= as_of
    ]
    direct_weight = math.fsum(
        observation.reliability * observation.weight_fraction
        for observation in direct_observations
    )
    distinct_days = len(
        {
            observation.observed_at.astimezone(UTC).date()
            for observation in direct_observations
        }
    )
    minimum_direct_weight = _MINIMUM_DIRECT_WEIGHT[topic.technical]

    # The documented posterior has a variance floor of 0.04. Keep this guard
    # for manually assembled states so a zero variance never creates NaN/Inf.
    variance = max(0.04, state.variance)
    standard_deviation = math.sqrt(variance)
    probability_below = _standard_normal_cdf(
        (_THRESHOLD - state.mu) / standard_deviation
    )
    probability_above_threshold = 1.0 - probability_below
    probability_above_mastery = 1.0 - _standard_normal_cdf(
        (_MASTERY_THRESHOLD - state.mu) / standard_deviation
    )

    if direct_weight < minimum_direct_weight:
        status: GateStatus = "unassessed"
    elif probability_below >= _CONFIDENCE_THRESHOLD:
        status = "gap" if distinct_days >= 2 else "at_risk"
    elif probability_above_mastery >= _CONFIDENCE_THRESHOLD:
        status = "mastered"
    elif probability_above_threshold >= _CONFIDENCE_THRESHOLD:
        status = "proficient"
    else:
        status = "at_risk"

    return GateResult(
        status=status,
        probability_below_threshold=probability_below,
        probability_at_or_above_threshold=probability_above_threshold,
        probability_at_or_above_mastery=probability_above_mastery,
        direct_weight=direct_weight,
        distinct_days=distinct_days,
        minimum_direct_weight=minimum_direct_weight,
    )
