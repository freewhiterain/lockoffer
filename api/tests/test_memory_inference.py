import math
import random
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.jobs import execute_async_job
from app.core.security import create_token
from app.models import (
    AsyncJob,
    KnowledgeEdge,
    KnowledgeState,
    MemoryIssue,
    MemoryObservation,
    MemorySource,
    User,
)
from app.services.memory_engine.corrections import (
    extract_correction_note,
    replace_correction_note,
)
from app.services.memory_engine.gate import GateResult, apply_evidence_gate
from app.services.memory_engine.inferencer import (
    InferenceObservation,
    InferenceState,
    infer_all,
)
from app.services.memory_engine.observer import observe_source
from app.services.memory_engine.projector import (
    ProjectionObservation,
    TopicProjection,
    project_memory,
)
from app.services.memory_engine.quotes import verify_quote
from app.services.memory_engine.recompute import recompute_user_memory
from app.services.memory_engine.source import upsert_source
from app.services.memory_engine.taxonomy import TAXONOMY, normalize_topic
from app.services.memory_recalculation import request_memory_recalculation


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


def test_replay_keeps_simultaneous_answers_in_source_order_and_preserves_legacy_ids():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    topic = "redis.persistence"
    rows = [
        InferenceObservation(
            id=row_id,
            topic_key=topic,
            observed_at=start,
            source_type="real_interview",
            source_id=source,
            source_order=order,
            reliability=1.0,
            score_normalized=score,
            weight_fraction=1 / 3,
        )
        for row_id, source, order, score in (
            ("c", "first", 2, 0.1),
            ("b", "first", 10, 0.1),
            ("a", "second", 1, 0.9),
        )
    ]
    # Two misses reach the 30-day floor before a success grows it by 45%.
    expected = infer_all(rows, as_of=start)[topic]
    assert expected.stability_days == 43.5
    assert expected.last_assessed_at == start
    assert infer_all(reversed(rows), as_of=start)[topic] == expected

    # A single recording must also replay the third answer last, even for new UUIDs.
    recording = [replace(row, id=uuid4(), source_id="first") for row in rows]
    recording[-1] = replace(recording[-1], source_order=11)
    assert infer_all(reversed(recording), as_of=start)[topic] == expected
    legacy = [replace(row, source_order=None) for row in rows]
    assert infer_all(legacy, as_of=start)[topic].stability_days == 32.625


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


def _projection_observation(
    *,
    identifier: str,
    source_id: str,
    ref_id: str,
    topic_key: str,
    source_type: str,
    observation_type: str,
    score: float | None,
    quote: str,
    source_order: int | None = None,
) -> ProjectionObservation:
    return ProjectionObservation(
        id=identifier,
        source_id=source_id,
        ref_id=ref_id,
        topic_key=topic_key,
        source_type=source_type,
        observation_type=observation_type,
        score_normalized=score,
        quote=quote,
        source_order=source_order,
    )


def _memory_auth_headers(user: User) -> dict[str, str]:
    token = create_token(str(user.id), token_type="access", settings=get_settings())
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_issue_lifecycle_open_resolved_recurred_stable_key(db_session) -> None:
    user = await _create_memory_user(db_session)
    first_at = datetime(2026, 12, 1, tzinfo=UTC)
    failures = [
        InferenceObservation(
            id=f"gap-answer-{index}",
            topic_key="redis.persistence",
            observed_at=first_at + timedelta(days=index - 1),
            source_type="real_interview",
            reliability=1.0,
            score_normalized=0.0,
        )
        for index in (1, 2)
    ]
    state = infer_all(failures, as_of=failures[-1].observed_at)["redis.persistence"]
    gate = apply_evidence_gate(
        topic_key="redis.persistence",
        state=state,
        observations=failures,
        as_of=failures[-1].observed_at,
    )
    topics = {"redis.persistence": TopicProjection(state=state, gate=gate)}
    jd_observation = _projection_observation(
        identifier="jd-redis-persistence",
        source_id="jd-source",
        ref_id="job-1",
        topic_key="redis.persistence",
        source_type="jd_target",
        observation_type="jd_requirement",
        score=None,
        quote="需要掌握 Redis AOF 持久化",
    )
    interview_observations = [
        _projection_observation(
            identifier=str(observation.id),
            source_id="interview-source",
            ref_id="interview-1",
            topic_key=observation.topic_key,
            source_type=observation.source_type,
            observation_type=observation.observation_type,
            score=observation.score_normalized,
            quote="Redis AOF 持久化回答错误",
        )
        for observation in failures
    ]

    await project_memory(
        db_session,
        user_id=user.id,
        topics=topics,
        observations=[*interview_observations, jd_observation],
        jd_topic_keys={"redis.persistence"},
    )
    original_issue = await db_session.scalar(
        select(MemoryIssue).where(
            MemoryIssue.user_id == user.id,
            MemoryIssue.issue_type == "knowledge_gap",
            MemoryIssue.topic_key == "redis.persistence",
        )
    )
    assert original_issue is not None
    assert original_issue.status == "open"
    original_key = original_issue.issue_key

    await project_memory(
        db_session,
        user_id=user.id,
        topics=topics,
        observations=interview_observations,
        jd_topic_keys=set(),
    )
    assert original_issue.status == "resolved"
    assert original_issue.evidence_ids == ["gap-answer-1", "gap-answer-2"]

    original_issue.evidence_ids = replace_correction_note(
        original_issue.evidence_ids,
        "项目复盘中承担了故障演练和告警治理。",
    )
    await db_session.flush()
    await project_memory(
        db_session,
        user_id=user.id,
        topics=topics,
        observations=[*interview_observations, jd_observation],
        jd_topic_keys={"redis.persistence"},
    )
    assert original_issue.issue_key == original_key
    assert original_issue.status == "recurred"
    assert jd_observation.id in original_issue.evidence_ids
    assert extract_correction_note(original_issue.evidence_ids) == (
        "项目复盘中承担了故障演练和告警治理。"
    )


@pytest.mark.parametrize("status", ["resolved", "dismissed"])
async def test_inactive_issue_drops_superseded_evidence_but_keeps_note(client, db_session, status):
    user = await _create_memory_user(db_session)
    source = dict(
        user_id=user.id,
        source_type="jd_target",
        ref_id=uuid4(),
        occurred_at=datetime(2026, 12, 1, tzinfo=UTC),
        content_text="岗位要求 Redis AOF 持久化",
    )
    old = await upsert_source(db_session, **source, version=1)
    observations = await observe_source(db_session, old)
    previous = next(row for row in observations if row.topic_key == "redis.persistence")
    note = "实际负责的是持久化告警治理。"
    issue = MemoryIssue(
        user_id=user.id,
        issue_key=f"history:{user.id}",
        issue_type="knowledge_gap",
        topic_key=previous.topic_key,
        title="需要加强 Redis 持久化",
        severity="medium",
        status=status,
        evidence_ids=replace_correction_note([str(previous.id)], note),
    )
    db_session.add(issue)
    await upsert_source(db_session, **source, version=2)
    await recompute_user_memory(db_session, user_id=user.id, as_of=old.occurred_at)

    response = await client.get("/api/v1/memory/issues", headers=_memory_auth_headers(user))
    assert response.status_code == 200
    (item,) = response.json()["data"]
    assert item["status"] == status
    assert item["correction_note"] == note
    assert item["evidence_ids"] == []


@pytest.mark.asyncio
async def test_projector_generates_all_issue_types_and_graph_edges(db_session) -> None:
    user = await _create_memory_user(db_session)
    assessed_at = datetime(2026, 12, 1, tzinfo=UTC)

    def state(mu: float, variance: float, mastery_score: int) -> InferenceState:
        return InferenceState(
            mu=mu,
            variance=variance,
            stability_days=90.0,
            mastery_score=mastery_score,
            last_assessed_at=assessed_at,
        )

    def gate(status: str, direct_weight: float = 1.0) -> GateResult:
        return GateResult(
            status=status,
            probability_below_threshold=0.1,
            probability_at_or_above_threshold=0.9,
            probability_at_or_above_mastery=0.8,
            direct_weight=direct_weight,
            distinct_days=2,
            minimum_direct_weight=1.0,
        )

    shared_source = "interview-source"
    observations = [
        _projection_observation(
            identifier="jd-evidence",
            source_id="jd-source",
            ref_id="job-1",
            topic_key="redis.persistence",
            source_type="jd_target",
            observation_type="jd_requirement",
            score=None,
            quote="需要 Redis 持久化经验",
        ),
        _projection_observation(
            identifier="claim-evidence",
            source_id="resume-source",
            ref_id="primary-resume",
            topic_key="redis.persistence",
            source_type="resume_claim",
            observation_type="resume_claim",
            score=None,
            quote="精通 Redis 持久化方案设计",
        ),
        _projection_observation(
            identifier="persistence-answer",
            source_id=shared_source,
            ref_id="interview-1",
            topic_key="redis.persistence",
            source_type="mock_interview",
            observation_type="answer_eval",
            score=0.2,
            quote="Redis 持久化回答",
        ),
        _projection_observation(
            identifier="replication-answer",
            source_id=shared_source,
            ref_id="interview-1",
            topic_key="redis.replication",
            source_type="mock_interview",
            observation_type="answer_eval",
            score=0.95,
            quote="Redis 主从复制回答扎实",
        ),
        _projection_observation(
            identifier="story-followup-1",
            source_order=101,
            source_id=shared_source,
            ref_id="project-experience-1",
            topic_key="beh.project_ownership",
            source_type="mock_interview",
            observation_type="experience_clarity",
            score=0.45,
            quote="项目经历追问一",
        ),
        _projection_observation(
            identifier="story-followup-2",
            source_order=102,
            source_id=shared_source,
            ref_id="project-experience-1",
            topic_key="beh.project_ownership",
            source_type="mock_interview",
            observation_type="experience_clarity",
            score=0.5,
            quote="项目经历追问二",
        ),
    ]
    topics = {
        "redis.persistence": TopicProjection(state=state(-1.0, 0.3, 24), gate=gate("gap")),
        "redis.replication": TopicProjection(state=state(3.0, 0.1, 97), gate=gate("mastered")),
        "beh.project_ownership": TopicProjection(
            state=state(0.0, 1.0, 50), gate=gate("unassessed", direct_weight=0.0)
        ),
    }

    await project_memory(
        db_session,
        user_id=user.id,
        topics=topics,
        observations=observations,
        jd_topic_keys={"redis.persistence"},
        primary_resume_topic_keys={"redis.persistence"},
        has_primary_resume=True,
    )

    issues = list(
        (await db_session.scalars(select(MemoryIssue).where(MemoryIssue.user_id == user.id))).all()
    )
    assert {issue.issue_type for issue in issues} == {
        "knowledge_gap",
        "resume_overclaim",
        "resume_underclaim",
        "story_unclear",
    }
    states = list(
        (
            await db_session.scalars(
                select(KnowledgeState).where(KnowledgeState.user_id == user.id)
            )
        ).all()
    )
    assert {item.topic_key for item in states} == set(topics)
    edges = list(
        (
            await db_session.scalars(select(KnowledgeEdge).where(KnowledgeEdge.user_id == user.id))
        ).all()
    )
    assert any(edge.edge_type == "contains" for edge in edges)
    assert any(edge.edge_type == "co_occurs" for edge in edges)


@pytest.mark.asyncio
async def test_recompute_skips_superseded_sources_and_reuses_observer_cache(db_session) -> None:
    user = await _create_memory_user(db_session)
    provider = _FixedMemoryProvider(
        {
            "observations": [
                {
                    "topic_key": "redis.persistence",
                    "observation_type": "answer_eval",
                    "score_normalized": 0.0,
                    "difficulty_level": 2,
                    "weight_fraction": 1.0,
                    "quote": "Redis AOF 持久化",
                }
            ]
        }
    )
    first_at = datetime(2026, 12, 1, tzinfo=UTC)
    repeated_source_ref = uuid4()
    superseded = await upsert_source(
        db_session,
        user_id=user.id,
        source_type="real_interview",
        ref_id=repeated_source_ref,
        version=1,
        occurred_at=first_at,
        content_text="今天面试讨论 Redis AOF 持久化。",
    )
    current = await upsert_source(
        db_session,
        user_id=user.id,
        source_type="real_interview",
        ref_id=repeated_source_ref,
        version=2,
        occurred_at=first_at,
        content_text="今天面试讨论 Redis AOF 持久化。",
    )
    second = await upsert_source(
        db_session,
        user_id=user.id,
        source_type="real_interview",
        ref_id=uuid4(),
        version=1,
        occurred_at=first_at + timedelta(days=1),
        content_text="今天面试讨论 Redis AOF 持久化。",
    )
    target = await upsert_source(
        db_session,
        user_id=user.id,
        source_type="jd_target",
        ref_id=uuid4(),
        version=1,
        occurred_at=first_at,
        content_text="岗位要求 Redis AOF 持久化",
    )
    assert current.is_superseded is False
    assert superseded.is_superseded is True

    first_result = await recompute_user_memory(
        db_session,
        user_id=user.id,
        as_of=first_at + timedelta(days=2),
        provider=provider,
    )
    second_result = await recompute_user_memory(
        db_session,
        user_id=user.id,
        as_of=first_at + timedelta(days=2),
        provider=provider,
    )

    stored = list(
        (
            await db_session.scalars(
                select(MemoryObservation).where(MemoryObservation.user_id == user.id)
            )
        ).all()
    )
    assert provider.calls == 2
    assert first_result == second_result
    assert first_result["active_sources"] == 3
    assert first_result["observations"] == 3
    assert len(stored) == 3
    assert all(row.source_id != superseded.id for row in stored)
    assert {row.source_id for row in stored} == {current.id, second.id, target.id}


@pytest.mark.asyncio
async def test_source_deletion_erases_conclusion_and_perf_3000(db_session) -> None:
    user = await _create_memory_user(db_session)
    first_at = datetime(2026, 12, 1, tzinfo=UTC)
    interview_sources = [
        await upsert_source(
            db_session,
            user_id=user.id,
            source_type="real_interview",
            ref_id=uuid4(),
            version=1,
            occurred_at=first_at + timedelta(days=index),
            content_text=(
                '{"observations":[{"topic_key":"redis.persistence",'
                '"observation_type":"answer_eval","score_normalized":0.0,'
                '"difficulty_level":2,"weight_fraction":1.0,'
                '"quote":"Redis AOF 持久化回答"}]}'
            ),
        )
        for index in (0, 1)
    ]
    await upsert_source(
        db_session,
        user_id=user.id,
        source_type="jd_target",
        ref_id=uuid4(),
        version=1,
        occurred_at=first_at,
        content_text="岗位要求 Redis AOF 持久化",
    )

    await recompute_user_memory(db_session, user_id=user.id, as_of=first_at + timedelta(days=2))
    issue = await db_session.scalar(
        select(MemoryIssue).where(
            MemoryIssue.user_id == user.id,
            MemoryIssue.issue_type == "knowledge_gap",
            MemoryIssue.topic_key == "redis.persistence",
        )
    )
    assert issue is not None
    assert issue.status == "open"

    for source in interview_sources:
        await db_session.delete(source)
    await db_session.flush()
    remaining_observations = list(
        (
            await db_session.scalars(
                select(MemoryObservation).where(
                    MemoryObservation.source_id.in_([source.id for source in interview_sources])
                )
            )
        ).all()
    )
    assert remaining_observations == []

    await recompute_user_memory(db_session, user_id=user.id, as_of=first_at + timedelta(days=2))
    state = await db_session.scalar(
        select(KnowledgeState).where(
            KnowledgeState.user_id == user.id,
            KnowledgeState.topic_key == "redis.persistence",
        )
    )
    assert state is not None
    assert state.status == "unassessed"
    assert issue.status == "resolved"
    remaining_id = await db_session.scalar(
        select(MemoryObservation.id).where(
            MemoryObservation.user_id == user.id, MemoryObservation.topic_key == issue.topic_key
        )
    )
    assert remaining_id is not None and issue.evidence_ids == [str(remaining_id)]

    started = time.perf_counter()
    infer_all(
        [
            InferenceObservation(
                id=f"delete-perf-{index}",
                topic_key=(
                    "redis.persistence",
                    "redis.replication",
                    "redis.cluster",
                    "redis.consistency",
                )[index % 4],
                observed_at=first_at + timedelta(days=index % 180),
                source_type="real_interview",
                reliability=1.0,
                score_normalized=(index % 11) / 10,
                weight_fraction=0.5,
            )
            for index in range(3000)
        ],
        as_of=first_at + timedelta(days=180),
    )
    assert time.perf_counter() - started < 0.5


@pytest.mark.asyncio
async def test_memory_recompute_background_job_persists_progress(db_session) -> None:
    user = await _create_memory_user(db_session)
    occurred_at = datetime(2026, 12, 1, tzinfo=UTC)
    await upsert_source(
        db_session,
        user_id=user.id,
        source_type="real_interview",
        ref_id=uuid4(),
        version=1,
        occurred_at=occurred_at,
        content_text=(
            '{"observations":[{"topic_key":"redis.persistence",'
            '"observation_type":"answer_eval","score_normalized":0.7,'
            '"difficulty_level":2,"weight_fraction":1.0,'
            '"quote":"Redis AOF 回答"}]}'
        ),
    )
    background_tasks = BackgroundTasks()
    job = await request_memory_recalculation(
        db_session,
        user.id,
        background_tasks=background_tasks,
    )
    await db_session.commit()

    assert job.job_type == "memory_recompute"
    assert job.status == "pending"
    assert job.progress == 0
    assert len(background_tasks.tasks) == 1

    session_factory = async_sessionmaker(
        bind=db_session.bind,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    await execute_async_job(job.id, session_factory=session_factory)
    await db_session.refresh(job)

    assert job.status == "completed"
    assert job.progress == 100
    assert job.result == {
        "active_sources": 1,
        "observations": 1,
        "topics": 5,
        "active_issues": 0,
    }
    state = await db_session.scalar(
        select(KnowledgeState).where(
            KnowledgeState.user_id == user.id,
            KnowledgeState.topic_key == "redis.persistence",
        )
    )
    assert state is not None


@pytest.mark.asyncio
async def test_background_job_records_failure_and_progress(db_session) -> None:
    user = await _create_memory_user(db_session)
    job = AsyncJob(
        user_id=user.id,
        job_type="unsupported_job",
        status="pending",
        progress=0,
        payload={},
    )
    db_session.add(job)
    await db_session.commit()
    session_factory = async_sessionmaker(
        bind=db_session.bind,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )

    await execute_async_job(job.id, session_factory=session_factory)
    await db_session.refresh(job)

    assert job.status == "failed"
    assert job.progress == 1
    assert job.error_message == "ValueError: memory recomputation failed"


@pytest.mark.asyncio
async def test_memory_issue_api_is_user_scoped_filters_and_persists_corrections(
    client: AsyncClient,
    db_session,
) -> None:
    user_a = await _create_memory_user(db_session)
    user_b = await _create_memory_user(db_session)
    open_issue = MemoryIssue(
        issue_key=f"api:{user_a.id}:open",
        user_id=user_a.id,
        issue_type="knowledge_gap",
        topic_key="redis.persistence",
        title="需要加强 Redis 持久化",
        evidence_ids=["evidence-1"],
        severity="high",
        status="open",
    )
    resolved_issue = MemoryIssue(
        issue_key=f"api:{user_a.id}:resolved",
        user_id=user_a.id,
        issue_type="knowledge_gap",
        topic_key="redis.replication",
        title="需要加强 Redis 主从复制",
        evidence_ids=["evidence-2"],
        severity="medium",
        status="resolved",
    )
    private_issue = MemoryIssue(
        issue_key=f"api:{user_b.id}:private",
        user_id=user_b.id,
        issue_type="story_unclear",
        topic_key="beh.project_ownership",
        title="私人项目经历",
        evidence_ids=["private-evidence"],
        severity="low",
        status="open",
    )
    db_session.add_all([open_issue, resolved_issue, private_issue])
    await db_session.commit()
    headers_a = _memory_auth_headers(user_a)
    headers_b = _memory_auth_headers(user_b)

    all_issues = await client.get("/api/v1/memory/issues", headers=headers_a)
    open_issues = await client.get(
        "/api/v1/memory/issues?status=open",
        headers=headers_a,
    )
    resolved_issues = await client.get(
        "/api/v1/memory/issues?status=resolved",
        headers=headers_a,
    )

    assert {item["id"] for item in all_issues.json()["data"]} == {
        str(open_issue.id),
        str(resolved_issue.id),
    }
    assert [item["id"] for item in open_issues.json()["data"]] == [str(open_issue.id)]
    assert [item["id"] for item in resolved_issues.json()["data"]] == [str(resolved_issue.id)]

    patched = await client.patch(
        f"/api/v1/memory/issues/{open_issue.id}",
        headers=headers_a,
        json={"status": "dismissed", "correction_note": "实际负责的是持久化告警治理。"},
    )
    assert patched.status_code == 200
    assert patched.json()["data"]["status"] == "dismissed"
    assert patched.json()["data"]["correction_note"] == "实际负责的是持久化告警治理。"
    assert patched.json()["data"]["evidence_ids"] == ["evidence-1"]

    private_patch = await client.patch(
        f"/api/v1/memory/issues/{private_issue.id}",
        headers=headers_a,
        json={"status": "dismissed"},
    )
    assert private_patch.status_code == 404
    own_get = await client.get("/api/v1/memory/issues", headers=headers_b)
    assert [item["id"] for item in own_get.json()["data"]] == [str(private_issue.id)]


@pytest.mark.asyncio
async def test_memory_source_delete_cascades_and_job_api_is_user_scoped(
    client: AsyncClient,
    db_session,
) -> None:
    user_a = await _create_memory_user(db_session)
    user_b = await _create_memory_user(db_session)
    occurred_at = datetime(2026, 12, 1, tzinfo=UTC)
    source_a = await upsert_source(
        db_session,
        user_id=user_a.id,
        source_type="real_interview",
        ref_id=uuid4(),
        version=1,
        occurred_at=occurred_at,
        content_text="Redis AOF 持久化回答",
    )
    source_b = await upsert_source(
        db_session,
        user_id=user_b.id,
        source_type="real_interview",
        ref_id=uuid4(),
        version=1,
        occurred_at=occurred_at,
        content_text="Redis 主从复制回答",
    )
    observation = MemoryObservation(
        user_id=user_a.id,
        source_id=source_a.id,
        input_hash="a" * 64,
        observer_version="v1.0",
        topic_key="redis.persistence",
        topic_label="Redis 持久化",
        domain_group="缓存与中间件",
        observation_type="answer_eval",
        score_normalized=0.7,
        difficulty_level=2,
        weight_fraction=1.0,
        quote="Redis AOF 持久化回答",
        observed_at=occurred_at,
    )
    private_job = AsyncJob(
        user_id=user_b.id,
        job_type="memory_recompute",
        status="completed",
        progress=100,
        payload={},
        result={"topics": 1},
    )
    db_session.add_all([observation, private_job])
    await db_session.commit()
    headers_a = _memory_auth_headers(user_a)
    headers_b = _memory_auth_headers(user_b)

    listed = await client.get("/api/v1/memory/sources", headers=headers_a)
    listed_b = await client.get("/api/v1/memory/sources", headers=headers_b)
    assert [item["id"] for item in listed.json()["data"]] == [str(source_a.id)]
    assert [item["id"] for item in listed_b.json()["data"]] == [str(source_b.id)]
    denied_delete = await client.delete(
        f"/api/v1/memory/sources/{source_b.id}",
        headers=headers_a,
    )
    assert denied_delete.status_code == 404

    deleted = await client.delete(
        f"/api/v1/memory/sources/{source_a.id}",
        headers=headers_a,
    )
    assert deleted.status_code == 200
    job_id = deleted.json()["data"]["job_id"]
    assert deleted.json()["data"]["deleted"] is True
    assert await db_session.get(MemorySource, source_a.id) is None
    assert (
        await db_session.scalar(
            select(MemoryObservation).where(MemoryObservation.id == observation.id)
        )
        is None
    )

    polled = await client.get(f"/api/v1/jobs/{job_id}", headers=headers_a)
    assert polled.status_code == 200
    assert polled.json()["data"]["status"] == "pending"
    denied_poll = await client.get(
        f"/api/v1/jobs/{private_job.id}",
        headers=headers_a,
    )
    assert denied_poll.status_code == 404

    queued = await client.post("/api/v1/memory/recompute", headers=headers_a)
    assert queued.status_code == 202
    assert queued.json()["data"]["status"] == "pending"
    assert queued.json()["data"]["job_id"]


@pytest.mark.asyncio
async def test_dashboard_graph_and_node_detail_read_recomputed_projection(
    client: AsyncClient,
    db_session,
) -> None:
    user = await _create_memory_user(db_session)
    first_at = datetime.now(UTC) - timedelta(days=2)
    answer_text = (
        '{"observations":[{"topic_key":"redis.persistence",'
        '"observation_type":"answer_eval","score_normalized":0.0,'
        '"difficulty_level":2,"weight_fraction":1.0,'
        '"quote":"Redis AOF 持久化回答"}]}'
    )
    for index in (0, 1):
        await upsert_source(
            db_session,
            user_id=user.id,
            source_type="real_interview",
            ref_id=uuid4(),
            version=1,
            occurred_at=first_at + timedelta(days=index),
            content_text=answer_text,
        )
    await upsert_source(
        db_session,
        user_id=user.id,
        source_type="jd_target",
        ref_id=uuid4(),
        version=1,
        occurred_at=first_at,
        content_text="岗位要求 Redis AOF 持久化",
    )

    await recompute_user_memory(db_session, user_id=user.id, as_of=first_at + timedelta(days=2))
    headers = _memory_auth_headers(user)
    graph_response = await client.get("/api/v1/dashboard/graph", headers=headers)
    assert graph_response.status_code == 200
    graph = graph_response.json()["data"]
    persistence_node = next(node for node in graph["nodes"] if node["id"] == "redis.persistence")
    assert persistence_node["data"]["status"] == "gap"
    assert graph["summary"]["gap"] >= 1

    detail_response = await client.get(
        "/api/v1/dashboard/graph/node/redis.persistence",
        headers=headers,
    )
    assert detail_response.status_code == 200
    detail = detail_response.json()["data"]
    assert detail["state"]["status"] == "gap"
    assert any(issue["type"] == "knowledge_gap" for issue in detail["issues"])
    assert detail["recent_observations"][0]["source_type"] == "real_interview"
    assert detail["recent_observations"][0]["quote"] == "Redis AOF 持久化回答"
