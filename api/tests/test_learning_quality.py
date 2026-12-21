"""Exercise memory and practice quality through their persisted, cross-session state."""

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select

from app.models import KnowledgeState
from app.schemas.interviews import InterviewSessionCreateBody
from app.services.interview_engine.question_bank import upsert_question_bank_items
from app.services.interview_engine.sessions import create_interview_session
from app.services.memory_engine.recompute import recompute_user_memory
from app.services.memory_engine.source import upsert_source

TOPIC = "redis.persistence"
START = datetime(2026, 1, 1, 12, tzinfo=UTC)
DAY = timedelta(days=1)


async def test_memory_replay_learning_then_inactivity(db_session, api_user):
    async def record(ref_id, day, score):
        return await upsert_source(
            db_session,
            user_id=api_user.id,
            source_type="real_interview",
            ref_id=ref_id,
            version=1,
            occurred_at=START + DAY * day,
            content_text=json.dumps(
                {
                    "topic_key": TOPIC,
                    "score_normalized": score,
                    "difficulty_level": 3,
                    "quote": "Redis 的 AOF 文件用于重放写操作。",
                },
                ensure_ascii=False,
            ),
        )

    async def snapshot(day):
        await recompute_user_memory(db_session, user_id=api_user.id, as_of=START + DAY * day)
        # Select scalar values so later recomputations cannot mutate earlier snapshots.
        state = KnowledgeState
        result = await db_session.execute(
            select(
                state.mu,
                state.variance,
                state.mastery_score,
                state.direct_question_count_180d,
                state.stability_days,
                state.last_assessed_at,
                state.next_review_at,
            ).where(state.user_id == api_user.id, state.topic_key == TOPIC)
        )
        return result.one()

    first_id = uuid4()
    original = await record(first_id, 0, 0.15)
    weak = await snapshot(0)
    assert weak.direct_question_count_180d == 1

    # Retrying an already processed event must not narrow the posterior or move a review.
    retried = await record(first_id, 0, 0.15)
    assert retried.id == original.id
    assert await snapshot(0) == weak

    # The same answer text on independent days is still fresh evidence.
    for day in (1, 4, 9):
        await record(uuid4(), day, 0.95)
    learned = await snapshot(9)
    assert learned.direct_question_count_180d == 4
    assert learned.mastery_score > weak.mastery_score
    assert learned.variance < weak.variance

    idle = await snapshot(60)
    stale = await snapshot(200)
    assert learned.mastery_score > idle.mastery_score > stale.mastery_score
    assert learned.mu > idle.mu > stale.mu > 0
    assert learned.variance < idle.variance < stale.variance
    assert idle.direct_question_count_180d == 4
    assert stale.direct_question_count_180d == 0
    assert idle.last_assessed_at == stale.last_assessed_at == START + 9 * DAY


async def _seed_focused_questions(db_session, api_user):
    api_user.target_level = "senior"
    prompts = [
        "Redis 重写 AOF 时，如何保留并发到达的新写命令？",
        "RDB 快照期间，写时复制对 Redis 的内存占用有什么影响？",
        "Redis 同时启用 RDB 和 AOF 时，重启后如何选择恢复文件？",
    ]
    await upsert_question_bank_items(
        db_session,
        [
            {"topic_key": TOPIC, "difficulty_level": 3, "question_text": question}
            for question in prompts
        ],
    )
    await db_session.commit()
    return prompts


async def test_focused_sessions_exhaust_matching_bank_before_repeating(
    client, db_session, api_user
):
    prompts = await _seed_focused_questions(db_session, api_user)
    seen = []
    for _ in range(2 * len(prompts)):
        response = await client.post(
            "/api/v1/interviews/sessions",
            json={"total_questions": 1, "role_category": "backend", "focus_topic_keys": [TOPIC]},
        )
        assert response.status_code == 201, response.text
        data = response.json()["data"]
        assert data["session"]["blueprint"]["coverage"]["bank_questions"] == 1
        (turn,) = data["turns"]
        assert (turn["topic_key"], turn["difficulty_level"]) == (TOPIC, 3)
        seen.append(turn["question_text"])
    assert set(seen[: len(prompts)]) == set(prompts)
    assert seen[len(prompts) :] == seen[: len(prompts)]


async def test_focus_rotates_drafts_without_reusing_attempted_questions(db_session, api_user):
    prompts = await _seed_focused_questions(db_session, api_user)
    body = InterviewSessionCreateBody(total_questions=1, focus_topic_keys=[TOPIC])

    async def start():
        _, (turn,) = await create_interview_session(db_session, user=api_user, body=body)
        return turn

    answered = await start()
    answered.answer_text = "我还没有想明白。"
    await db_session.flush()
    drafts = [(await start()).question_text for _ in range(4)]
    assert set(drafts[:2]) == set(prompts) - {answered.question_text}
    assert drafts[2:] == drafts[:2]
