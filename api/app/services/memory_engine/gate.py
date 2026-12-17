from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from app.services.memory_engine.inferencer import InferenceObservation, InferenceState
from app.services.memory_engine.taxonomy import TAXONOMY

GateStatus = Literal["unassessed", "gap", "at_risk", "mastered", "proficient"]
STATUS_LABELS = {
    "mastered": "熟练",
    "proficient": "掌握",
    "at_risk": "薄弱",
    "gap": "待补强",
    "unassessed": "待评估",
}

_MINIMUM_DIRECT_WEIGHT = {True: 1.0, False: 2.0}
_THRESHOLD = 0.25
_MASTERY_THRESHOLD = 0.85
_CONFIDENCE_THRESHOLD = 0.70
_EVIDENCE_WINDOW = timedelta(days=180)
_REVIEW_INTERVALS = (1, 3, 7, 14, 30)
_INTERVAL_CAP = {"unassessed": 1, "gap": 1, "at_risk": 3, "proficient": 14, "mastered": 30}


@dataclass(frozen=True, slots=True)
class GateResult:
    status: GateStatus
    probability_below_threshold: float
    probability_at_or_above_threshold: float
    probability_at_or_above_mastery: float
    direct_weight: float
    distinct_days: int
    minimum_direct_weight: float
    next_review_at: datetime | None = None


def _review_date(
    latest: datetime | None, daily_minimums: dict[date, float], status: GateStatus
) -> datetime | None:
    """Space successful practice days, anchored to the answer, never the rebuild time."""
    if latest is None:
        return None
    # Like the retry flow, scores below 75 need another attempt. Repeated attempts
    # within that UTC date cannot erase the miss or advance multiple steps.
    streak = 0
    for day in sorted(daily_minimums, reverse=True):
        if daily_minimums[day] < 0.75:
            break
        streak += 1
    # Skip first-day maintenance only if every answer passed. A miss still
    # needs a next-day review even when the posterior is strong.
    if status in {"proficient", "mastered"} and len(daily_minimums) == 1 and streak == 1:
        return None
    step = min(max(0, streak - 1), len(_REVIEW_INTERVALS) - 1)
    return latest + timedelta(days=min(_REVIEW_INTERVALS[step], _INTERVAL_CAP[status]))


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
        and observation.is_assessed_answer
        and cutoff <= observation.observed_at <= as_of
    ]
    direct_weight = math.fsum(
        observation.reliability * observation.weight_fraction for observation in direct_observations
    )
    daily_minimums: dict[date, float] = {}
    for answer in direct_observations:
        assert answer.score_normalized is not None
        day = answer.observed_at.astimezone(UTC).date()
        daily_minimums[day] = min(answer.score_normalized, daily_minimums.get(day, 1.0))
    distinct_days = len(daily_minimums)
    latest = max((answer.observed_at for answer in direct_observations), default=None)
    minimum_direct_weight = _MINIMUM_DIRECT_WEIGHT[topic.technical]

    # The documented posterior has a variance floor of 0.04. Keep this guard
    # for manually assembled states so a zero variance never creates NaN/Inf.
    variance = max(0.04, state.variance)
    standard_deviation = math.sqrt(variance)
    probability_below = _standard_normal_cdf((_THRESHOLD - state.mu) / standard_deviation)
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
        next_review_at=_review_date(latest, daily_minimums, status),
    )
