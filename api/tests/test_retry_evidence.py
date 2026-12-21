import json
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import delete, select

from app.models import (
    InterviewSession,
    InterviewTurn,
    KnowledgeState,
    MemoryObservation,
    MemorySource,
    User,
)
from app.providers.llm import MockLLMProvider
from app.schemas.reviews import AudioReviewTurnReport
from app.services.interview_engine.audio_assessment import memory_evidence
from app.services.interview_engine.audio_review import _update_memory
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
        turn = next(t for t in turns if t.id == source.ref_id)
        assert observed[0].source_order == turn.turn_index * 2 + 1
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


@pytest.mark.parametrize("scenario", ["audio", "mock", "retry", "unstamped_retry"])
async def test_repeated_quotes_survive_caching_and_rebuild(db_session, review, scenario):
    _, session, turns = review
    first, second = turns
    second.answer_text = first.answer_text
    second.topic_key = first.topic_key
    orders = [2, 4]
    weights = [0.5, 0.5]
    if scenario == "audio":
        reports = [
            AudioReviewTurnReport(
                turn_index=t.turn_index,
                topic_key=t.topic_key,
                topic_label="Redis 持久化",
                score=t.score,
                question_text=t.question_text,
                answer_text=t.answer_text,
                quote=t.answer_text,
                quote_verified=True,
                reference_answer="列举故障恢复步骤。",
                used_fallback=False,
            )
            for t in reversed(turns)
        ]
        await _update_memory(db_session, session, [], memory_evidence(reports))
    else:
        if scenario.endswith("retry"):
            first.retry_answer_text = first.answer_text
            first.retry_score = first.score
            if scenario == "retry":
                first.evaluation_json = {"retry_submitted_at": session.completed_at.isoformat()}
            second.score = 90
            orders = [2, 3, 4]
            weights = [0.25, 0.25, 0.5]
        await _save_mock(db_session, session, list(reversed(turns)))

    source = (await db_session.scalars(select(MemorySource))).one()
    initial = await observe_source(db_session, source)
    assert [row.source_order for row in initial] == orders
    assert [row.weight_fraction for row in initial] == weights
    assert all(row.observed_at == source.occurred_at for row in initial)
    cached = await observe_source(db_session, source)
    assert [row.id for row in cached] == [row.id for row in initial]

    async def snapshot():
        await recompute_user_memory(db_session, user_id=session.user_id, as_of=source.occurred_at)
        state = await db_session.scalar(
            select(KnowledgeState).where(KnowledgeState.topic_key == first.topic_key)
        )
        assert state.direct_question_count_180d == pytest.approx(source.reliability)
        assert state.last_assessed_at == source.occurred_at and not state.spans_multiple_days
        # Two misses reach the 30-day floor before a later success grows stability.
        assert state.stability_days == (43.5 if scenario.endswith("retry") else 30)
        return state.mu, state.variance, state.status, state.next_review_at

    original = await snapshot()
    await db_session.execute(
        delete(MemoryObservation).where(MemoryObservation.source_id == source.id)
    )
    assert await snapshot() == original


async def test_legacy_audio_recovers_distinct_grades_without_reobserving_plain_text(
    db_session, review
):
    _, session, turns = review
    item = {
        "topic_key": turns[0].topic_key,
        "observation_type": "answer_eval",
        "score_normalized": 0.2,
        "weight_fraction": 0.5,
        "quote": turns[0].answer_text,
    }
    answers = [item, {**item, "score_normalized": 0.9}, item]
    structured = json.dumps(
        {"session_id": str(session.id), "transcript_hash": "a" * 64, "observations": answers},
        ensure_ascii=False,
    )
    plain = item["quote"]
    provider = MockLLMProvider([json.dumps({"observations": answers})])
    for text in (plain, json.dumps({"observations": answers}, ensure_ascii=False), structured):
        source = await upsert_source(
            db_session,
            user_id=session.user_id,
            source_type="real_interview",
            ref_id=session.id if text == structured else uuid4(),
            version=1,
            occurred_at=session.completed_at,
            content_text=text,
        )
        if text == structured:
            # Simulate a v1.0 cache that discarded the second question.
            db_session.add(
                MemoryObservation(
                    **item,
                    user_id=session.user_id,
                    source_id=source.id,
                    topic_label="Redis 持久化",
                    domain_group="缓存",
                    observer_version="v1.0",
                    input_hash=sha256((text + "v1.0").encode()).hexdigest(),
                    observed_at=source.occurred_at,
                )
            )
            await db_session.flush()
        rows = await observe_source(db_session, source, provider=provider)
        if text == structured:
            assert [r.score_normalized for r in rows] == [0.2, 0.9]
            assert [r.source_order for r in rows] == [0, 1]
            persisted = select(MemoryObservation.id).where(MemoryObservation.source_id == source.id)
            assert set(await db_session.scalars(persisted)) == {r.id for r in rows}
        else:
            assert len(rows) == 1 and rows[0].source_order is None
            assert rows[0].observer_version == "v1.0"
    await recompute_user_memory(db_session, user_id=session.user_id, provider=provider)
    assert len(provider.requests) == 1


@pytest.mark.parametrize("kind", ["mock_interview", "real_interview"])
async def test_only_bound_and_valid_turns_can_disambiguate_quotes(db_session, review, kind):
    _, session, turns = review
    item = {
        "turn_index": 1,
        "attempt": "initial",
        "topic_key": turns[0].topic_key,
        "score_normalized": 0.2,
        "quote": turns[0].answer_text,
    }
    invalid = [
        {"quote": "同题同轮的另一条引文。", "score_normalized": 0.9},
        {"turn_index": True, "attempt": "retry"},
        {"turn_index": "2"},
        {"turn_index": -1},
        {"turn_index": 2**30},
        {"turn_index": 2, "quote": ""},
        {"turn_index": 3, "attempt": "another"},
        {"turn_index": 4, "retry_submitted_at": session.completed_at.isoformat()},
        {"turn_index": 5, "attempt": "retry", "retry_submitted_at": "2000-01-01T00:00:00Z"},
    ]
    if kind == "real_interview":
        invalid.extend([{"turn_index": 0}, {"attempt": "retry"}])
    payload = {
        "session_id": str(session.id),
        "observations": [item, *(item | change for change in invalid)],
    }
    if kind == "real_interview":
        payload["transcript_hash"] = "a" * 64
    provider = MockLLMProvider([])
    for ref_id in (session.id, uuid4()):
        source = await upsert_source(
            db_session,
            user_id=session.user_id,
            source_type=kind,
            ref_id=ref_id,
            version=1,
            occurred_at=session.completed_at,
            content_text=json.dumps(payload, ensure_ascii=False),
        )
        rows = await observe_source(db_session, source, provider=provider)
        expected = [(2, 0.2)] if ref_id == session.id else []
        assert [(r.source_order, r.score_normalized) for r in rows] == expected
    assert not provider.requests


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


@pytest.mark.parametrize(
    ("kind", "grade"),
    [
        ("mock", {"skipped": True}),
        ("mock", {"provisional": True}),
        ("real_audio_review", {"used_fallback": True}),
        ("real_audio_review", {"skipped": True, "used_fallback": False}),
    ],
)
async def test_skips_and_estimates_cannot_be_replayed_as_grades(
    client, db_session, review, kind, grade
):
    headers, session, turns = review
    original = turns[0]
    session.session_kind = kind
    original.evaluation_json = grade
    original.retry_question_text = "请说明 AOF 的可靠性。"
    await db_session.commit()
    path = f"/api/v1/interviews/turns/{original.id}/retry"
    start = await client.post(path + "/start", headers=headers)
    submit = await client.post(
        path + "/submit", headers=headers, json={"answer_text": original.answer_text}
    )
    assert start.status_code == submit.status_code == 409
    await db_session.refresh(original)
    assert original.retry_score is None and original.retry_answer_text is None
    assert not await db_session.scalar(
        select(MemorySource.id).where(MemorySource.user_id == session.user_id)
    )
