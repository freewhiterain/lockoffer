from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.services.memory_engine.source import RELIABILITY_WEIGHTS
from app.services.memory_engine.taxonomy import TAXONOMY

_INITIAL_MU = 0.0
_INITIAL_VARIANCE = 1.0
_INITIAL_STABILITY_DAYS = 90.0
_DIFFICULTY_OFFSETS = {1: -0.6, 2: 0.0, 3: 0.6}
_SHARED_FACTOR_RHO = 0.18
_MIN_VARIANCE = 0.04
_THETA_MIN = -4.0
_THETA_MAX = 4.0
_SECONDS_PER_DAY = 86_400.0


def _shared_topics() -> dict[str, tuple[str, ...]]:
    groups: dict[str, list[str]] = {}
    for topic in TAXONOMY.values():
        groups.setdefault(topic.shared_factor, []).append(topic.topic_key)
    return {
        key: tuple(other for other in group if other != key)
        for group in groups.values()
        for key in group
    }


_SIBLINGS = _shared_topics()


@dataclass(frozen=True, slots=True)
class InferenceObservation:
    id: str | UUID
    topic_key: str
    observed_at: datetime
    source_type: str
    reliability: float
    score_normalized: float | None
    difficulty_level: int = 2
    weight_fraction: float = 1.0
    observation_type: str = "answer_eval"
    source_id: str | UUID | None = None
    source_order: int | None = None

    def __post_init__(self) -> None:
        if self.observed_at.tzinfo is None or self.observed_at.utcoffset() is None:
            raise ValueError("observed_at must be timezone-aware")
        if self.topic_key not in TAXONOMY:
            raise ValueError(f"unknown memory topic: {self.topic_key}")
        if not math.isfinite(self.reliability) or not 0.0 <= self.reliability <= 1.0:
            raise ValueError("reliability must be a finite value in [0, 1]")
        if not math.isfinite(self.weight_fraction) or not 0.0 <= self.weight_fraction <= 1.0:
            raise ValueError("weight_fraction must be a finite value in [0, 1]")
        if self.score_normalized is not None and (
            not math.isfinite(self.score_normalized) or not 0.0 <= self.score_normalized <= 1.0
        ):
            raise ValueError("score_normalized must be None or a finite value in [0, 1]")
        if self.difficulty_level not in _DIFFICULTY_OFFSETS:
            raise ValueError("difficulty_level must be 1, 2, or 3")

    @property
    def is_assessed_answer(self) -> bool:
        return (
            self.source_type in {"real_interview", "mock_interview"}
            and self.observation_type == "answer_eval"
            and self.score_normalized is not None
            and self.reliability * self.weight_fraction > 0
        )


@dataclass(frozen=True, slots=True)
class InferenceState:
    mu: float
    variance: float
    stability_days: float
    mastery_score: int
    last_assessed_at: datetime | None


@dataclass(slots=True)
class _MutableState:
    mu: float = _INITIAL_MU
    variance: float = _INITIAL_VARIANCE
    stability_days: float = _INITIAL_STABILITY_DAYS
    last_updated_at: datetime | None = None
    last_assessed_at: datetime | None = None


def _sigmoid(value: float) -> float:
    if value >= 0.0:
        exp_value = math.exp(-value)
        return 1.0 / (1.0 + exp_value)
    exp_value = math.exp(value)
    return exp_value / (1.0 + exp_value)


def _decay(state: _MutableState, at: datetime) -> None:
    if state.last_updated_at == at:
        return
    if state.last_updated_at is None:
        state.last_updated_at = at
        return
    elapsed_days = max(
        0.0,
        (at - state.last_updated_at).total_seconds() / _SECONDS_PER_DAY,
    )
    gamma = math.exp(-elapsed_days / state.stability_days)
    gamma_squared = gamma * gamma
    state.mu = gamma * state.mu + (1.0 - gamma) * _INITIAL_MU
    state.variance = gamma_squared * state.variance + (1.0 - gamma_squared) * _INITIAL_VARIANCE
    state.last_updated_at = at


def _posterior_update(
    state: _MutableState,
    *,
    score: float,
    difficulty_level: int,
    effective_weight: float,
) -> float:
    prior_mu = state.mu
    prior_variance = state.variance
    difficulty_offset = _DIFFICULTY_OFFSETS[difficulty_level]
    theta = prior_mu

    for _ in range(8):
        probability = _sigmoid(theta - difficulty_offset)
        gradient = -(theta - prior_mu) / prior_variance + effective_weight * (score - probability)
        hessian = -1.0 / prior_variance - effective_weight * probability * (1.0 - probability)
        updated = min(_THETA_MAX, max(_THETA_MIN, theta - gradient / hessian))
        # Identical floating-point inputs would repeat the same Newton step.
        if updated == theta:
            break
        theta = updated

    probability = _sigmoid(theta - difficulty_offset)
    hessian = -1.0 / prior_variance - effective_weight * probability * (1.0 - probability)
    state.mu = theta
    state.variance = max(_MIN_VARIANCE, -1.0 / hessian)
    return theta - prior_mu


def _mastery_score(mu: float) -> int:
    return round(100.0 * _sigmoid(1.15 * mu))


def _apply_observation(
    states: dict[str, _MutableState],
    observation: InferenceObservation,
) -> None:
    score = observation.score_normalized
    effective_weight = observation.reliability * observation.weight_fraction
    if observation.observation_type == "experience_clarity":
        return
    if score is None or effective_weight <= 0.0:
        return

    state = states[observation.topic_key]
    _decay(state, observation.observed_at)
    delta_mu = _posterior_update(
        state,
        score=score,
        difficulty_level=observation.difficulty_level,
        effective_weight=effective_weight,
    )
    if observation.is_assessed_answer:
        state.last_assessed_at = observation.observed_at
        if score >= 0.65:
            state.stability_days = min(720.0, state.stability_days * 1.45)
        else:
            state.stability_days = max(30.0, state.stability_days * 0.5)

    # Siblings share the ability change, not direct assessment or stability evidence.
    if delta_mu:
        for sibling_key in _SIBLINGS[observation.topic_key]:
            sibling = states[sibling_key]
            _decay(sibling, observation.observed_at)
            sibling.mu = min(
                _THETA_MAX,
                max(_THETA_MIN, sibling.mu + _SHARED_FACTOR_RHO * delta_mu),
            )


def _replay_order(item: InferenceObservation) -> tuple[datetime, str, int, str]:
    # Legacy observations have no source order and retain their original ID tie-break.
    # Keep simultaneous interviews separate before comparing their own turn numbers.
    row_id = str(item.id)
    if item.source_order is None:
        return item.observed_at, row_id, 0, row_id
    return item.observed_at, f"{item.source_type}:{item.source_id}", item.source_order, row_id


def infer_all(
    observations: Iterable[InferenceObservation],
    *,
    as_of: datetime,
) -> dict[str, InferenceState]:
    """Infer deterministic per-topic ability states from validated observations."""
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")

    ordered = sorted(observations, key=_replay_order)
    mutable = {topic_key: _MutableState() for topic_key in TAXONOMY}

    for observation in ordered:
        # External material cannot become ability evidence through a stale source weight.
        if observation.observed_at > as_of or not RELIABILITY_WEIGHTS.get(observation.source_type):
            continue
        _apply_observation(mutable, observation)

    results: dict[str, InferenceState] = {}
    for topic_key in sorted(mutable):
        state = mutable[topic_key]
        if state.last_updated_at is not None:
            _decay(state, as_of)
        results[topic_key] = InferenceState(
            mu=state.mu,
            variance=state.variance,
            stability_days=state.stability_days,
            mastery_score=_mastery_score(state.mu),
            last_assessed_at=state.last_assessed_at,
        )
    return results
