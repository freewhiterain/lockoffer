from datetime import UTC, datetime, timedelta
from uuid import uuid4

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import create_token
from app.models import Application, InterviewSchedule, JobDescription, KnowledgeState, User
from app.services.job_intake import requirement_topics
from app.services.memory_engine.review_queue import build_review_queue
from app.services.memory_engine.taxonomy import TAXONOMY

URL = "/api/v1/memory/review-queue"


async def _user(db: AsyncSession) -> User:
    user = User(email=f"{uuid4()}@example.org", password_hash="test", name="复习")
    db.add(user)
    await db.flush()
    return user


def _state(
    user: User, topic: str, status: str, at: datetime, weight: float = 2.4
) -> KnowledgeState:
    return KnowledgeState(
        user_id=user.id,
        topic_key=topic,
        topic_label=TAXONOMY[topic].topic_label,
        domain_group=TAXONOMY[topic].domain_group,
        status=status,
        mastery_score=45,
        prob_below_threshold=0.9,
        spans_multiple_days=status == "gap",
        direct_question_count_180d=weight,
        last_assessed_at=at,
    )


async def test_queue_excludes_indirect_old_mastered_and_foreign_states(
    db_session: AsyncSession,
) -> None:
    now = datetime.now(UTC)
    user = await _user(db_session)
    other = await _user(db_session)
    db_session.add_all(
        [
            _state(user, "react.concurrent", "unassessed", now, 0),
            _state(user, "react.testing", "mastered", now),
            _state(user, "js.event_loop", "proficient", now),
            _state(user, "mysql.index", "at_risk", now - timedelta(days=181)),
            _state(other, "redis.persistence", "gap", now),
        ]
    )
    await db_session.flush()
    queue = await build_review_queue(db_session, user_id=user.id, as_of=now, limit=6)
    assert queue == {"total": 0, "due_count": 0, "items": []}


async def test_queue_keeps_scheduled_miss_on_otherwise_strong_first_day(
    db_session: AsyncSession,
) -> None:
    now = datetime.now(UTC)
    user = await _user(db_session)
    state = _state(user, "redis.persistence", "proficient", now - timedelta(days=1))
    state.next_review_at = now
    db_session.add(state)
    await db_session.flush()

    queue = await build_review_queue(db_session, user_id=user.id, as_of=now, limit=6)
    assert queue["total"] == queue["due_count"] == 1
    (item,) = queue["items"]
    assert item["status"] == "proficient"
    assert item["review_at"] == now
    assert "低于 75 分" in item["reasons"][0]


async def test_queue_preserves_status_and_schedules_cross_day_review(
    db_session: AsyncSession,
) -> None:
    now = datetime.now(UTC)
    last_week = now - timedelta(days=7)
    user = await _user(db_session)
    scheduled = _state(user, "mysql.index", "gap", last_week)
    scheduled.next_review_at = now + timedelta(days=2)
    pending = _state(user, "beh.motivation", "unassessed", now, 0.8)
    db_session.add_all(
        [
            _state(user, "data.sql", "at_risk", last_week),
            _state(user, "js.event_loop", "gap", last_week),
            pending,
            scheduled,
        ]
    )
    await db_session.flush()
    queue = await build_review_queue(db_session, user_id=user.id, as_of=now, limit=6)
    assert queue["total"] == 4
    assert queue["due_count"] == 2
    items = queue["items"]
    assert [i["topic_key"] for i in items[:2]] == ["js.event_loop", "data.sql"]
    assert items[2]["review_at"] == scheduled.next_review_at
    assert items[3]["status"] == "unassessed"
    assert "不足" in items[3]["reasons"][0]
    assert items[3]["direct_evidence_weight_180d"] == 0.8
    assert items[3]["practice"]["interview_type"] == "hr"
    assert items[3]["review_at"] == now + timedelta(days=1)
    assert not db_session.dirty
    tomorrow = await build_review_queue(
        db_session, user_id=user.id, as_of=now + timedelta(days=1), limit=1
    )
    assert tomorrow["due_count"] == 3
    assert len(tomorrow["items"]) == 1


async def test_matching_interview_prioritizes_one_click_practice(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    now = datetime.now(UTC)
    user = await _user(db_session)
    job = JobDescription(
        user_id=user.id,
        title="前端工程师",
        company="测试",
        role_category="frontend",
        raw_text="React",
        parsed_requirements=[{"skill_tag": "react.concurrent"}, {"skill_tag": "react.testing"}],
    )
    db_session.add(job)
    await db_session.flush()
    application = Application(user_id=user.id, job_id=job.id, stage="interview_1")
    db_session.add(application)
    await db_session.flush()
    react = _state(user, "react.concurrent", "at_risk", now - timedelta(hours=2))
    db_session.add_all([_state(user, "mysql.index", "gap", now - timedelta(days=4)), react])
    for hours, status, event in [
        (1, "cancelled", "interview"),
        (3, "upcoming", "result_notice"),
        (18, "upcoming", "interview"),
        (30, "upcoming", "interview"),
    ]:
        db_session.add(
            InterviewSchedule(
                title="日程",
                event_type=event,
                status=status,
                start_at=now + timedelta(hours=hours),
                end_at=now + timedelta(hours=hours + 1),
                application_id=application.id,
                user_id=user.id,
            )
        )
    await db_session.commit()
    token = create_token(str(user.id), token_type="access", settings=get_settings())
    headers = {"Authorization": f"Bearer {token}"}
    assert (await client.get(URL)).status_code == 401
    assert (await client.get(URL + "?limit=0", headers=headers)).status_code == 400
    response = await client.get(URL + "?limit=1", headers=headers)
    assert response.status_code == 200
    queue = response.json()["data"]
    assert queue["total"] == 2  # JD-only topic react.testing must not be added.
    assert queue["due_count"] == 2
    (item,) = queue["items"]
    assert item["topic_key"] == "react.concurrent"
    assert item["practice"]["application_id"] == str(application.id)
    assert datetime.fromisoformat(item["interview_at"]) == now + timedelta(hours=18)
    assert item["practice"]["focus_topic_keys"] == ["react.concurrent"]
    practice = await client.post(
        "/api/v1/interviews/sessions", headers=headers, json=item["practice"]
    )
    assert practice.status_code == 201
    (turn,) = practice.json()["data"]["turns"]
    assert turn["topic_key"] == "react.concurrent"

    react.last_assessed_at = now
    await db_session.flush()
    after = await build_review_queue(db_session, user_id=user.id, as_of=now, limit=6)
    assert after["due_count"] == 1
    assert after["items"][1]["topic_key"] == "react.concurrent"
    assert after["items"][1]["review_at"] == now + timedelta(hours=1)


async def test_auto_memory_slot_uses_due_order_within_severity_and_keeps_focus(
    db_session, client, api_user
):
    now = datetime.now(UTC)
    recent = _state(api_user, "mysql.index", "at_risk", now)
    due = _state(api_user, "redis.persistence", "at_risk", now - timedelta(days=2))
    other = await _user(db_session)
    db_session.add_all(
        [
            recent,
            due,
            _state(other, "java.collections", "gap", now - timedelta(days=3)),
            _state(api_user, "arch.rate_limit", "unassessed", now - timedelta(days=7), 0.8),
            _state(api_user, "arch.system_design", "gap", now - timedelta(days=181)),
        ]
    )
    await db_session.commit()

    async def first_slot(*focus):
        response = await client.post(
            "/api/v1/interviews/sessions",
            json={
                "role_category": "backend",
                "total_questions": 1,
                "focus_topic_keys": list(focus),
            },
        )
        assert response.status_code == 201
        return response.json()["data"]["session"]["blueprint"]["slots"][0]

    slot = await first_slot()
    assert slot["quota_type"] == "memory"
    assert slot["topic_key"] == due.topic_key
    gap = _state(api_user, "network.tcp", "gap", now)
    db_session.add(gap)
    await db_session.commit()
    # A due risk should not displace a higher-severity gap.
    assert (await first_slot())["topic_key"] == gap.topic_key
    selected = await first_slot(recent.topic_key)
    assert selected["is_focus"] and selected["topic_key"] == recent.topic_key


async def test_only_live_applications_bring_forward_all_matching_topics(db_session, api_user):
    now = datetime.now(UTC)
    topics = ["mysql.index", "redis.persistence", "kafka.idempotency"]
    db_session.add_all(
        [_state(api_user, key, "at_risk", now - timedelta(hours=4)) for key in topics]
    )
    job = JobDescription(
        user_id=api_user.id,
        title="后端工程师",
        company="示例",
        role_category="backend",
        raw_text="后端",
        parsed_requirements=[
            {"skill_tag": "redis.persistence", "text": "熟悉 Redis 持久化和 MySQL 覆盖索引"},
            {"topic_key": "kafka.idempotency"},
        ],
    )
    db_session.add(job)
    await db_session.flush()
    for hours, stage in enumerate(["archived", "rejected", "offer", "resume_screen"], 1):
        application = Application(user_id=api_user.id, job_id=job.id, stage=stage)
        db_session.add(application)
        await db_session.flush()
        db_session.add(
            InterviewSchedule(
                title="技术面试",
                event_type="interview",
                status="upcoming",
                start_at=now + timedelta(hours=hours),
                end_at=now + timedelta(hours=hours + 1),
                application_id=application.id,
                user_id=api_user.id,
            )
        )
    await db_session.flush()
    queue = await build_review_queue(db_session, user_id=api_user.id, as_of=now, limit=5)
    assert queue["due_count"] == 3
    assert {item["practice"]["application_id"] for item in queue["items"]} == {str(application.id)}
    application.stage = "archived"
    await db_session.flush()
    queue = await build_review_queue(db_session, user_id=api_user.id, as_of=now, limit=5)
    assert queue["due_count"] == 0
    assert all(item["interview_at"] is None for item in queue["items"])


def test_requirement_topics_keep_distinct_skills_without_expanding_shared_or_nested_aliases():
    row = {"skill_tag": "redis.persistence", "text": "熟悉事务隔离与 MVCC、Sentinel、AOF 和 RDB"}
    assert [t.topic_key for t in requirement_topics(row)] == [
        "redis.persistence",
        "mysql.transaction",
    ]
