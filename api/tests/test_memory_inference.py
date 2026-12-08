import math
import random
import time
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models import MemoryObservation, MemorySource, User
from app.services.memory_engine.gate import apply_evidence_gate
from app.services.memory_engine.inferencer import (
    InferenceObservation,
    InferenceState,
    infer_all,
)
from app.services.memory_engine.observer import observe_source
from app.services.memory_engine.quotes import verify_quote
from app.services.memory_engine.source import upsert_source
from app.services.memory_engine.taxonomy import TAXONOMY, normalize_topic


def test_taxonomy_normalization_and_dirty_node_blocking() -> None:
    topic = normalize_topic("RDB 和 AOF")

    assert topic is not None
    assert topic.topic_key == "redis.persistence"
    assert len(TAXONOMY) >= 150
    assert normalize_topic("好公司") is None
    assert normalize_topic("大厂") is None
    assert normalize_topic("工作经验") is None
    assert normalize_topic("综合素质") is None


def test_verify_quote_exact_and_fuzzy_asr() -> None:
    source = "项目里通过 Redis AOF 重写降低写放大，确保高峰期服务稳定。"

    assert verify_quote("通过 Redis AOF 重写降低写放大", source)
    assert verify_quote("通过 Redis AOF 重写降低写放长", source)
    assert not verify_quote("独立设计了全球金融交易核心系统", source)
    assert not verify_quote("短", source)


async def _create_memory_user(db_session) -> User:
    user = User(
        email=f"memory-{uuid4().hex}@example.com",
        password_hash="test-only-hash",
        name="Memory Test",
    )
    db_session.add(user)
    await db_session.flush()
    return user


@pytest.mark.asyncio
async def test_source_key_idempotency_and_supersede(db_session) -> None:
    user = await _create_memory_user(db_session)
    ref_id = uuid4()
    occurred_at = datetime(2026, 12, 1, tzinfo=UTC)
    first = await upsert_source(
        db_session,
        user_id=user.id,
        source_type="resume_claim",
        ref_id=ref_id,
        version=1,
        occurred_at=occurred_at,
        content_text="熟悉 Redis RDB 与 AOF 持久化。",
    )
    repeated = await upsert_source(
        db_session,
        user_id=user.id,
        source_type="resume_claim",
        ref_id=ref_id,
        version=1,
        occurred_at=occurred_at,
        content_text="熟悉 Redis RDB 与 AOF 持久化。",
    )
    second = await upsert_source(
        db_session,
        user_id=user.id,
        source_type="resume_claim",
        ref_id=ref_id,
        version=2,
        occurred_at=occurred_at + timedelta(days=1),
        content_text="熟悉 Redis AOF 持久化及恢复。",
    )

    rows = list(
        (
            await db_session.scalars(
                select(MemorySource).where(
                    MemorySource.user_id == user.id,
                    MemorySource.source_type == "resume_claim",
                    MemorySource.ref_id == ref_id,
                )
            )
        ).all()
    )
    assert first.id == repeated.id
    assert first.reliability == 0.3
    assert second.version == 2
    assert len(rows) == 2
    assert first.is_superseded is True
    assert second.is_superseded is False


class _FixedMemoryProvider:
    def __init__(self, response: dict) -> None:
        self.response = response
        self.calls = 0

    async def complete_structured(self, messages, *, response_model, **kwargs):
        del messages, kwargs
        self.calls += 1
        return response_model.model_validate(self.response)


@pytest.mark.asyncio
async def test_observer_normalizes_topic_verifies_quote_and_caches(db_session) -> None:
    user = await _create_memory_user(db_session)
    source = await upsert_source(
        db_session,
        user_id=user.id,
        source_type="mock_interview",
        ref_id=uuid4(),
        version=1,
        occurred_at=datetime(2026, 12, 1, tzinfo=UTC),
        content_text="复盘中梳理了内部组件的稳定性边界。",
    )
    provider = _FixedMemoryProvider(
        {
            "observations": [
                {
                    "topic_key": "redis.persistence",
                    "observation_type": "answer_eval",
                    "score_normalized": 0.8,
                    "difficulty_level": 2,
                    "weight_fraction": 1.0,
                    "quote": "梳理了内部组件的稳定性边界",
                }
            ]
        }
    )

    first = await observe_source(db_session, source, provider=provider)
    second = await observe_source(db_session, source, provider=provider)

    assert len(first) == 1
    assert first[0].topic_key == "redis.persistence"
    assert first[0].quote == "梳理了内部组件的稳定性边界"
    assert second[0].id == first[0].id
    assert provider.calls == 1


@pytest.mark.asyncio
async def test_observer_drops_unverified_quotes(db_session) -> None:
    user = await _create_memory_user(db_session)
    source = await upsert_source(
        db_session,
        user_id=user.id,
        source_type="mock_interview",
        ref_id=uuid4(),
        version=1,
        occurred_at=datetime(2026, 12, 1, tzinfo=UTC),
        content_text="复盘中梳理了内部组件的稳定性边界。",
    )
    provider = _FixedMemoryProvider(
        {
            "observations": [
                {
                    "topic_key": "redis.persistence",
                    "observation_type": "answer_eval",
                    "score_normalized": 0.8,
                    "difficulty_level": 2,
                    "weight_fraction": 1.0,
                    "quote": "主导全球 Redis 核心架构重构并提升 90%",
                }
            ]
        }
    )

    observations = await observe_source(db_session, source, provider=provider)

    assert observations == []
    stored = list(
        (
            await db_session.scalars(
                select(MemoryObservation).where(MemoryObservation.source_id == source.id)
            )
        ).all()
    )
    assert stored == []
    assert provider.calls == 1


def test_determinism_under_shuffled_input() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    observations = [
        InferenceObservation(
            id=f"observation-{index:03}",
            topic_key="redis.persistence",
            observed_at=start + timedelta(days=index % 31),
            source_type="real_interview",
            reliability=1.0,
            score_normalized=(index % 10) / 10,
            difficulty_level=(index % 3) + 1,
            weight_fraction=0.5,
        )
        for index in range(100)
    ]
    shuffled = list(observations)
    random.Random(2026).shuffle(shuffled)
    as_of = start + timedelta(days=40)

    first = infer_all(observations, as_of=as_of)
    second = infer_all(shuffled, as_of=as_of)

    assert first.keys() == second.keys()
    for topic_key in first:
        assert abs(first[topic_key].mu - second[topic_key].mu) < 1e-12
        assert abs(first[topic_key].variance - second[topic_key].variance) < 1e-12
        assert abs(first[topic_key].stability_days - second[topic_key].stability_days) < 1e-12


def test_jd_target_has_zero_effect_on_ability_mu() -> None:
    start = datetime(2026, 12, 1, tzinfo=UTC)
    targets = [
        InferenceObservation(
            id=f"jd-{index}",
            topic_key="redis.persistence",
            observed_at=start + timedelta(days=index),
            source_type="jd_target",
            reliability=0.0,
            score_normalized=1.0,
            difficulty_level=3,
            weight_fraction=1.0,
        )
        for index in range(10)
    ]

    states = infer_all(targets, as_of=start + timedelta(days=9))

    assert states["redis.persistence"].mu == 0.0
    assert states["redis.persistence"].variance == 1.0


def test_shared_factor_propagation_without_shrinking_sibling_variance() -> None:
    occurred_at = datetime(2026, 12, 1, tzinfo=UTC)
    observation = InferenceObservation(
        id="redis-answer-1",
        topic_key="redis.persistence",
        observed_at=occurred_at,
        source_type="real_interview",
        reliability=1.0,
        score_normalized=0.9,
        difficulty_level=2,
        weight_fraction=1.0,
    )

    states = infer_all([observation], as_of=occurred_at)
    sibling = states["redis.replication"]

    assert sibling.mu > 0.0
    assert sibling.variance == 1.0


def test_forgetting_decay_and_stability_update() -> None:
    occurred_at = datetime(2026, 1, 1, tzinfo=UTC)
    correct = InferenceObservation(
        id="correct-answer",
        topic_key="redis.persistence",
        observed_at=occurred_at,
        source_type="mock_interview",
        reliability=0.8,
        score_normalized=0.9,
        difficulty_level=2,
        weight_fraction=1.0,
    )
    wrong = InferenceObservation(
        id="wrong-answer",
        topic_key="redis.persistence",
        observed_at=occurred_at,
        source_type="mock_interview",
        reliability=0.8,
        score_normalized=0.2,
        difficulty_level=2,
        weight_fraction=1.0,
    )

    recent = infer_all([correct], as_of=occurred_at)["redis.persistence"]
    forgotten = infer_all([correct], as_of=occurred_at + timedelta(days=180))["redis.persistence"]
    after_wrong = infer_all([wrong], as_of=occurred_at)["redis.persistence"]

    assert recent.stability_days == 130.5
    assert after_wrong.stability_days == 45.0
    assert abs(forgotten.mu) < abs(recent.mu)
    assert forgotten.variance > recent.variance


def test_performance_3000_observations() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    topic_keys = (
        "redis.persistence",
        "redis.replication",
        "redis.cluster",
        "redis.consistency",
    )
    observations = [
        InferenceObservation(
            id=f"perf-{index:04}",
            topic_key=topic_keys[index % len(topic_keys)],
            observed_at=start + timedelta(days=index % 180),
            source_type="real_interview",
            reliability=1.0,
            score_normalized=(index % 11) / 10,
            difficulty_level=(index % 3) + 1,
            weight_fraction=0.5,
        )
        for index in range(3000)
    ]

    started = time.perf_counter()
    states = infer_all(observations, as_of=start + timedelta(days=180))
    elapsed = time.perf_counter() - started

    assert states
    assert elapsed < 0.5


def test_resume_claim_cannot_bypass_evidence_gate() -> None:
    occurred_at = datetime(2026, 12, 1, tzinfo=UTC)
    claim = InferenceObservation(
        id="resume-claim-1",
        topic_key="redis.persistence",
        observed_at=occurred_at,
        source_type="resume_claim",
        reliability=0.3,
        score_normalized=1.0,
        difficulty_level=3,
        weight_fraction=1.0,
        observation_type="resume_claim",
    )
    state = infer_all([claim], as_of=occurred_at)["redis.persistence"]

    result = apply_evidence_gate(
        topic_key="redis.persistence",
        state=state,
        observations=[claim],
        as_of=occurred_at,
    )

    assert result.status == "unassessed"
    assert result.direct_weight == 0.0


def test_single_day_failure_is_at_risk_not_gap() -> None:
    occurred_at = datetime(2026, 12, 1, 10, tzinfo=UTC)
    failure = InferenceObservation(
        id="redis-failure-1",
        topic_key="redis.persistence",
        observed_at=occurred_at,
        source_type="real_interview",
        reliability=1.0,
        score_normalized=0.0,
        difficulty_level=2,
        weight_fraction=1.0,
    )
    state = infer_all([failure], as_of=occurred_at)["redis.persistence"]

    result = apply_evidence_gate(
        topic_key="redis.persistence",
        state=state,
        observations=[failure],
        as_of=occurred_at,
    )

    assert result.status == "at_risk"
    assert result.probability_below_threshold >= 0.7
    assert result.distinct_days == 1


def test_multi_day_failure_becomes_gap() -> None:
    first_at = datetime(2026, 12, 1, 10, tzinfo=UTC)
    failures = [
        InferenceObservation(
            id=f"redis-failure-{index}",
            topic_key="redis.persistence",
            observed_at=first_at + timedelta(days=index - 1),
            source_type="real_interview",
            reliability=1.0,
            score_normalized=0.0,
            difficulty_level=2,
            weight_fraction=1.0,
        )
        for index in (1, 2)
    ]
    state = infer_all(failures, as_of=failures[-1].observed_at)["redis.persistence"]

    result = apply_evidence_gate(
        topic_key="redis.persistence",
        state=state,
        observations=failures,
        as_of=failures[-1].observed_at,
    )

    assert result.status == "gap"
    assert result.probability_below_threshold >= 0.7
    assert result.distinct_days == 2


def test_gate_uses_180_day_window_and_category_weight() -> None:
    as_of = datetime(2026, 12, 1, tzinfo=UTC)
    state = InferenceState(
        mu=4.0,
        variance=0.04,
        stability_days=90.0,
        mastery_score=99,
        last_assessed_at=None,
    )
    observations = [
        InferenceObservation(
            id="boundary-question",
            topic_key="pm.requirement",
            observed_at=as_of - timedelta(days=180),
            source_type="real_interview",
            reliability=0.5,
            score_normalized=0.9,
        ),
        InferenceObservation(
            id="outside-window-question",
            topic_key="pm.requirement",
            observed_at=as_of - timedelta(days=181),
            source_type="real_interview",
            reliability=0.5,
            score_normalized=0.9,
        ),
    ]

    result = apply_evidence_gate(
        topic_key="pm.requirement",
        state=state,
        observations=observations,
        as_of=as_of,
    )

    assert result.direct_weight == 0.5
    assert result.minimum_direct_weight == 2.0
    assert result.status == "unassessed"


def test_gate_returns_finite_probabilities_for_zero_variance() -> None:
    as_of = datetime(2026, 12, 1, tzinfo=UTC)
    state = InferenceState(
        mu=0.0,
        variance=0.0,
        stability_days=90.0,
        mastery_score=50,
        last_assessed_at=None,
    )

    result = apply_evidence_gate(
        topic_key="redis.persistence",
        state=state,
        observations=[],
        as_of=as_of,
    )

    assert result.status == "unassessed"
    assert math.isfinite(result.probability_below_threshold)
    assert math.isfinite(result.probability_at_or_above_threshold)
    assert math.isfinite(result.probability_at_or_above_mastery)
