import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import select

from app.models import InterviewSession, InterviewTurn, KnowledgeState, MemorySource, User
from app.services.interview_engine.mock_evidence import persist_mock_interview_memory
from app.services.memory_engine.observer import observe_source
from app.services.memory_engine.recompute import recompute_user_memory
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


async def _save_mock(db, session, turns):
    session.session_kind = "mock_interview"
    await persist_mock_interview_memory(
        db,
        session=session,
        turns=turns,
        user_id=session.user_id,
        background_tasks=BackgroundTasks(),
    )
    await db.commit()


async def _states(db, user_id):
    await recompute_user_memory(db, user_id=user_id)
    rows = await db.scalars(select(KnowledgeState).where(KnowledgeState.user_id == user_id))
    return {row.topic_key: row for row in rows if row.direct_question_count_180d}


async def test_retry_after_deleting_latest_revision_only_records_new_answer(
    client, db_session, review
):
    headers, session, turns = review
    first, second = turns
    await _save_mock(db_session, session, turns)
    old = "删除前的练习，说明写回策略。"
    await _practice(client, headers, first, old)
    active = select(MemorySource).where(
        MemorySource.user_id == session.user_id, MemorySource.is_superseded.is_(False)
    )
    previous = (await db_session.scalars(active)).one()
    assert previous.version == 2 and old in previous.content_text
    removed = await client.delete(f"/api/v1/memory/sources/{previous.id}", headers=headers)
    assert removed.status_code == 200
    assert not await _states(db_session, session.user_id)

    fresh = "这次使用覆盖索引，避免回表。"
    await _practice(client, headers, second, fresh)
    replacement = (await db_session.scalars(active)).one()
    assert replacement.id != previous.id and replacement.occurred_at > previous.occurred_at
    assert old not in replacement.content_text and "原始录音" not in replacement.content_text
    (observation,) = await observe_source(db_session, replacement)
    assert observation.topic_key == second.topic_key and observation.quote == fresh
    assert observation.score_normalized == pytest.approx(second.retry_score / 100)
    states = await _states(db_session, session.user_id)
    assert set(states) == {second.topic_key}
    assert states[second.topic_key].last_assessed_at == replacement.occurred_at


@pytest.mark.parametrize("short_answer", ["不会", "。。。！"])
async def test_short_retry_does_not_halve_evidence_when_another_turn_is_retried(
    client, db_session, review, short_answer
):
    headers, session, turns = review
    first, second = turns
    await _save_mock(db_session, session, turns)
    initial = await _states(db_session, session.user_id)
    weight = initial[first.topic_key].direct_question_count_180d
    assert weight == pytest.approx(0.4)

    short = await _practice(client, headers, first, short_answer)
    assert short["memory_job_id"] is None
    await _practice(client, headers, second, "通过覆盖索引避免回表。")
    updated = await _states(db_session, session.user_id)
    assert updated[first.topic_key].direct_question_count_180d == pytest.approx(weight)
    assert updated[first.topic_key].last_assessed_at == session.completed_at
    assert updated[second.topic_key].direct_question_count_180d == pytest.approx(weight)


async def test_delayed_mock_retries_retain_their_own_dates_and_original_weight(
    client, db_session, review
):
    headers, session, turns = review
    await _save_mock(db_session, session, turns)
    first, second = turns
    initial = await _states(db_session, session.user_id)
    assert initial[first.topic_key].next_review_at < datetime.now(UTC)

    # Neither a client-supplied timestamp nor repeating the exact initial quote
    # should confuse which answer was submitted on the later date.
    path = f"/api/v1/interviews/turns/{first.id}/retry/submit"
    forged = await client.post(
        path,
        headers=headers,
        json={"answer_text": first.answer_text, "retry_submitted_at": "2020-01-01T00:00:00Z"},
    )
    assert forged.status_code == 400
    start = datetime.now(UTC)
    await _practice(client, headers, first, first.answer_text)
    stop = datetime.now(UTC)
    after_first = await _states(db_session, session.user_id)
    state = after_first[first.topic_key]
    submitted = state.last_assessed_at
    assert start <= submitted <= stop
    assert state.next_review_at == submitted + timedelta(days=1)
    assert state.spans_multiple_days and state.direct_question_count_180d == pytest.approx(0.4)
    assert after_first[second.topic_key].last_assessed_at == session.completed_at

    await _practice(client, headers, second, "再结合实际查询条件选择覆盖索引。")
    after_second = await _states(db_session, session.user_id)
    assert after_second[first.topic_key].last_assessed_at == submitted
    assert after_second[second.topic_key].last_assessed_at >= stop
    sources = list(await db_session.scalars(select(MemorySource).order_by(MemorySource.version)))
    assert [source.is_superseded for source in sources] == [True, True, False]
    assert all(source.occurred_at == session.completed_at for source in sources)
    deleted = await client.delete(f"/api/v1/memory/sources/{sources[-1].id}", headers=headers)
    assert deleted.status_code == 200
    assert await _states(db_session, session.user_id) == {}


async def test_unstamped_historical_retries_keep_the_original_source_date(
    client, db_session, review
):
    headers, session, turns = review
    first, second = turns
    first.retry_answer_text = "老记录里没有单独的二刷时间。"
    first.retry_score = 71
    await _save_mock(db_session, session, turns)
    original = session.completed_at
    session.completed_at = None
    await db_session.commit()

    await _practice(client, headers, second, "通过回表次数评估查询成本。")
    states = await _states(db_session, session.user_id)
    assert states[first.topic_key].last_assessed_at == original
    assert not states[first.topic_key].spans_multiple_days
    assert states[first.topic_key].direct_question_count_180d == pytest.approx(0.4)
    assert states[second.topic_key].last_assessed_at > original


async def test_retry_of_an_expired_mock_only_counts_the_recent_attempt(client, db_session, review):
    headers, session, turns = review
    session.completed_at = datetime.now(UTC) - timedelta(days=181)
    await _save_mock(db_session, session, turns)
    assert await _states(db_session, session.user_id) == {}
    await _practice(client, headers, turns[0], "按业务恢复窗口选择日志刷盘策略。")
    states = await _states(db_session, session.user_id)
    assert list(states) == [turns[0].topic_key]
    only = states[turns[0].topic_key]
    assert not only.spans_multiple_days
    assert only.direct_question_count_180d == pytest.approx(0.2)


async def test_retry_dates_require_stamped_mock_answers_with_explicit_evidence(db_session, review):
    _, session, turns = review
    item = {
        "topic_key": turns[0].topic_key,
        "score_normalized": 0.8,
        "retry_submitted_at": datetime.now(UTC).isoformat(),
        "quote": "这段回答来自面试。",
    }
    for kind, answer in [
        ("real_interview", item),
        ("mock_interview", {**item, "quote": ""}),
        ("mock_interview", {**item, "retry_submitted_at": "2026-01-02T00:00:00"}),
        ("mock_interview", {**item, "retry_submitted_at": "2000-01-01T00:00:00Z"}),
    ]:
        ref_id = uuid4()
        source = await upsert_source(
            db_session,
            user_id=session.user_id,
            source_type=kind,
            ref_id=ref_id,
            version=1,
            occurred_at=session.completed_at,
            content_text=json.dumps({"session_id": str(ref_id), "observations": [answer]}),
        )
        assert await observe_source(db_session, source) == []
