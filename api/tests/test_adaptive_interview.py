"""Evidence-based practice across the planner, question bank and local fallback."""

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.models import Application, JobDescription, User
from app.providers.llm import MockLLMProvider
from app.schemas.interviews import InterviewSessionCreateBody
from app.services.interview_engine.blueprint import generate_questions, plan_blueprint
from app.services.interview_engine.question_bank import upsert_question_bank_items
from app.services.interview_engine.sessions import create_interview_session
from app.services.memory_engine.recompute import recompute_user_memory
from app.services.memory_engine.source import upsert_source

TOPIC = "redis.persistence"


def _memory(status: str) -> dict:
    return {"topic_key": TOPIC, "quota_type": "memory", "previous_weakness": status}


@pytest.mark.parametrize(
    ("stage", "expected"), [("internship", 1), ("campus", 1), ("junior", 2), ("senior", 3)]
)
async def test_review_changes_angle_within_the_required_level(stage, expected):
    questions = []
    for status in ("gap", "at_risk"):
        plan = plan_blueprint(
            candidates={"memory": [_memory(status)]},
            employment_type=stage,
            days_until=1,
            total_questions=1,
        )
        (slot,) = plan.slots
        assert (slot.topic_key, slot.quota_type, slot.difficulty_level) == (
            TOPIC,
            "memory",
            expected,
        )
        assert slot.review_angle and slot.review_angle in slot.selection_reason
        (question,) = await generate_questions([slot], provider=MockLLMProvider())
        questions.append(question.question_text)
    assert questions[0] != questions[1]


def test_sprint_does_not_raise_gated_review_to_level_three():
    plan = plan_blueprint(
        candidates={
            "memory": [_memory("gap"), _memory("at_risk") | {"topic_key": "mysql.index"}],
            "jd": [{"topic_key": "kafka.idempotency", "quota_type": "jd"}],
        },
        days_until=1,
        employment_type="full_time",
        focus_topic_keys=[TOPIC],
        total_questions=3,
    )
    assert [(s.topic_key, s.difficulty_level) for s in plan.slots] == [
        (TOPIC, 1),
        ("mysql.index", 2),
        ("kafka.idempotency", 3),
    ]
    assert plan.slots[0].is_focus
    assert sum(plan.quotas.values()) == len(plan.slots)


async def test_only_the_changed_or_leaking_prompts_are_replaced_locally():
    plan = plan_blueprint(
        candidates={"memory": [_memory("gap")]},
        employment_type="junior",
        focus_topic_keys=[TOPIC, "mysql.index", "kafka.idempotency"],
        total_questions=3,
    )
    repeated = "订单写入后突然断电，你如何判断 Redis 下次启动能够恢复到哪一步？"
    safe = "收到两次完全一致的订单消息时，怎样避免重复扣款？"
    proposed = [
        repeated,
        "为什么这个查询走了全表扫描？参考答案：优化器根据代价选择全表扫描。",
        safe,
    ]
    provider = MockLLMProvider(
        [
            json.dumps(
                {
                    "questions": [
                        {"order": s.order, "topic_key": s.topic_key, "question_text": text}
                        for s, text in zip(plan.slots, proposed, strict=True)
                    ]
                }
            )
        ]
    )
    plan.slots[1].previous_weakness = "私密的历史评价"
    plan.slots[1].resume_excerpt = "其他经历的简历原文"
    first, second, third = await generate_questions(
        plan.slots, provider=provider, recent_questions=[repeated.replace("？", "?")]
    )
    assert first.question_text != repeated
    assert "参考答案" not in second.question_text
    assert third.question_text == safe
    context = provider.requests[0][1]["content"]
    assert plan.slots[0].review_angle in context
    for private in ("私密的历史评价", "其他经历的简历原文", "订单写入后突然断电", "gap"):
        assert private not in context


async def test_focus_uses_only_owners_gated_evidence_and_rotates_matching_questions(
    db_session, api_user, client
):
    saved = await client.patch("/api/v1/auth/me", json={"target_level": "auto"})
    assert saved.json()["data"]["target_level"] == "auto"
    other = User(
        email="other@example.org", name="另一位", password_hash="unused", target_level="full_time"
    )
    db_session.add(other)
    easy = "请用购物车举一个例子，解释 Redis 持久化能解决什么问题？"
    medium = "Redis 进行 AOF 重写期间如何处理新到达的写操作？"
    leaking = "Redis 持久化如何配置？提示：可以结合 RDB 和 AOF 两种方式。"
    await upsert_question_bank_items(
        db_session,
        [
            {"topic_key": TOPIC, "difficulty_level": level, "question_text": text}
            for level, text in [(1, easy), (2, medium), (2, leaking)]
        ],
    )
    body = InterviewSessionCreateBody(total_questions=1, focus_topic_keys=[TOPIC])

    async def start(user):
        session, (turn,) = await create_interview_session(db_session, user=user, body=body)
        (slot,) = session.blueprint_json["slots"]
        return slot["previous_weakness"], turn.difficulty_level, turn.question_text

    now = datetime.now(UTC)

    async def add_miss(days_ago):
        await upsert_source(
            db_session,
            user_id=api_user.id,
            source_type="mock_interview",
            ref_id=uuid4(),
            version=1,
            occurred_at=now - timedelta(days=days_ago),
            content_text=json.dumps(
                {
                    "topic_key": TOPIC,
                    "score_normalized": 0.05,
                    "quote": "我还没弄清楚 Redis 的持久化。",
                },
                ensure_ascii=False,
            ),
        )
        await recompute_user_memory(db_session, user_id=api_user.id, as_of=now)

    await add_miss(1)
    # One mock answer is only 0.8 evidence. No personalization yet.
    assert await start(api_user) == ("", 2, medium)
    await add_miss(1)
    status, level, text = await start(api_user)
    assert (status, level) == ("at_risk", 2)
    assert text not in (easy, medium, leaking)
    await add_miss(0)
    assert await start(api_user) == ("gap", 1, easy)
    assert await start(other) == ("", 2, medium)
    sessions = "/api/v1/interviews/sessions"
    request = body.model_dump(mode="json")
    practice = await client.post(sessions, json=request)
    assert practice.json()["data"]["turns"][0]["difficulty_level"] == 1
    await client.patch("/api/v1/auth/me", json={"target_level": "senior"})
    advanced = await client.post(sessions, json=request)
    assert advanced.json()["data"]["turns"][0]["difficulty_level"] == 3


@pytest.mark.parametrize("employment_type", ["internship", "campus"])
async def test_auto_level_still_respects_a_linked_entry_level_job(
    client, db_session, api_user, employment_type
):
    saved = await client.patch("/api/v1/auth/me", json={"target_level": "auto"})
    assert saved.status_code == 200
    job = JobDescription(
        user_id=api_user.id,
        title="后端工程师",
        company="测试公司",
        employment_type=employment_type,
        role_category="backend",
        raw_text="Redis",
        parsed_requirements=[],
    )
    db_session.add(job)
    await db_session.flush()
    application = Application(user_id=api_user.id, job_id=job.id, stage="applied")
    db_session.add(application)
    await db_session.flush()
    sessions = "/api/v1/interviews/sessions"
    request = {"total_questions": 1, "focus_topic_keys": [TOPIC]}
    standalone = await client.post(sessions, json=request)
    linked = await client.post(sessions, json={**request, "application_id": str(application.id)})
    assert standalone.json()["data"]["turns"][0]["difficulty_level"] == 2
    assert linked.json()["data"]["turns"][0]["difficulty_level"] == 1
