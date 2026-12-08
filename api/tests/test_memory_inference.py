from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models import MemoryObservation, MemorySource, User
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
