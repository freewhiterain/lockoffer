import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.models import InterviewSession, InterviewTurn, MemorySource, User
from app.services.memory_engine.observer import observe_source
from app.services.memory_engine.source import upsert_source


@pytest.fixture
async def review(client, db_session):
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "review@example.com", "password": "RetryTesting123", "name": "Test"},
    )
    assert response.status_code == 201
    headers = {"Authorization": f"Bearer {response.json()['data']['access_token']}"}
    user_id = await db_session.scalar(select(User.id).where(User.email == "review@example.com"))
    session = InterviewSession(
        user_id=user_id,
        session_kind="real_audio_review",
        interview_type="tech_1",
        status="completed",
        report_json={"is_demo": False},
        completed_at=datetime.now(UTC) - timedelta(days=3),
    )
    db_session.add(session)
    await db_session.flush()
    turns = [
        InterviewTurn(
            session_id=session.id,
            turn_index=index,
            quota_type="real_audio",
            topic_key=key,
            difficulty_level=2,
            question_text=question,
            answer_text=f"原始录音第 {index} 题回答，仅供复盘。",
            score=52,
            evaluation_json={"score": 52},
        )
        for index, (key, question) in enumerate(
            [("redis.persistence", "AOF 如何保证可靠性？"), ("mysql.index", "何时需要回表？")],
            start=1,
        )
    ]
    db_session.add_all(turns)
    await db_session.flush()
    return headers, session, turns


async def _practice(client, headers, turn, text):
    base = f"/api/v1/interviews/turns/{turn.id}/retry"
    started = await client.post(f"{base}/start", headers=headers)
    assert started.status_code == 200
    submitted = await client.post(f"{base}/submit", headers=headers, json={"answer_text": text})
    assert submitted.status_code == 200, submitted.text
    return submitted.json()["data"]


async def test_each_recording_retry_is_new_mock_evidence_only(client, db_session, review):
    headers, session, turns = review
    original = await upsert_source(
        db_session,
        user_id=session.user_id,
        source_type="real_interview",
        ref_id=session.id,
        version=1,
        occurred_at=session.completed_at,
        content_text="原始录音证据",
    )
    answers = ["根据容灾要求选择 AOF 策略。", "利用覆盖索引可避免额外回表。"]
    for turn, text in zip(turns, answers, strict=True):
        submitted = await _practice(client, headers, turn, text)
        assert submitted["memory_job_id"]
    await db_session.refresh(original)
    assert original.content_text == "原始录音证据" and not original.is_superseded
    assert original.version == 1 and original.reliability == 1
    retries = list(
        await db_session.scalars(
            select(MemorySource).where(MemorySource.source_type == "mock_interview")
        )
    )
    assert {row.ref_id for row in retries} == {turn.id for turn in turns}
    assert len(retries) == 2
    for source in retries:
        answer = answers[0] if source.ref_id == turns[0].id else answers[1]
        assert source.reliability == 0.8 and source.occurred_at > original.occurred_at
        assert "原始录音" not in source.content_text
        observed = await observe_source(db_session, source)
        assert [row.quote for row in observed] == [answer]
    assert (
        await client.delete(f"/api/v1/memory/sources/{retries[0].id}", headers=headers)
    ).is_success
    assert await db_session.get(MemorySource, original.id) is not None


async def test_demo_is_blocked_at_both_retry_entry_points(client, db_session, review):
    headers, session, turns = review
    session.report_json = {"is_demo": True}
    turns[0].retry_question_text = "之前已经生成的题目"
    await db_session.flush()
    route = f"/api/v1/interviews/turns/{turns[0].id}/retry"
    assert (await client.post(f"{route}/start", headers=headers)).status_code == 409
    rejected = await client.post(f"{route}/submit", headers=headers, json={"answer_text": "答案"})
    assert rejected.status_code == 409 and "演示" in rejected.json()["message"]
    assert turns[0].retry_score is None
    assert await db_session.scalar(select(MemorySource)) is None


async def test_deleted_mock_source_does_not_return_on_another_retry(client, db_session, review):
    headers, session, turns = review
    session.session_kind = "mock_interview"
    first = await upsert_source(
        db_session,
        user_id=session.user_id,
        source_type="mock_interview",
        ref_id=session.id,
        version=1,
        occurred_at=session.completed_at,
        content_text="原始证据",
    )
    deleted = await client.delete(f"/api/v1/memory/sources/{first.id}", headers=headers)
    assert deleted.status_code == 200
    for turn in turns:
        await _practice(client, headers, turn, f"我重新回答第 {turn.turn_index} 题。")
    active = list(
        await db_session.scalars(select(MemorySource).where(MemorySource.is_superseded.is_(False)))
    )
    assert len(active) == 2
    assert all("原始录音" not in row.content_text for row in active)
    assert all(len(json.loads(row.content_text)["observations"]) == 1 for row in active)
