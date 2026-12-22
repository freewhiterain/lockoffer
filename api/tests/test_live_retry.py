"""Retry comparisons with controlled model outputs and independent database sessions."""

import asyncio
import json
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
from fastapi import BackgroundTasks
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.responses import APIError
from app.models import InterviewSession, InterviewTurn, MemorySource, User
from app.providers.llm import MockLLMProvider, OpenAICompatibleProvider
from app.services.interview_engine import retry
from app.services.interview_engine.assessment import GRADING_SCALE
from app.services.interview_engine.evaluation import evaluate_answer_with_llm
from app.services.interview_engine.retry_evaluation import compare_attempts

WRONG = "RDB 追加写命令日志，重启重放，AOF 保存快照。"
RIGHT = "AOF 追加写命令日志，重启重放，RDB 保存快照。"
VALID = json.dumps(
    {
        "initial_score": ["无", "无"],
        "retry_score": ["全", "全"],
        "strengths": ["恢复原理"],
        "improvements": [],
    }
)


@pytest.fixture
async def completed(test_engine):
    factory = async_sessionmaker(test_engine, expire_on_commit=False)
    async with factory.begin() as db:
        user = User(name="二刷", email="review@example.org", password_hash="unused")
        db.add(user)
        await db.flush()
        session = InterviewSession(
            user_id=user.id,
            session_kind="mock_interview",
            status="completed",
            completed_at=datetime.now(UTC),
            report_json={"overall_score": 20},
        )
        db.add(session)
        await db.flush()
        turn = InterviewTurn(
            session_id=session.id,
            turn_index=1,
            topic_key="redis.persistence",
            question_text="Redis 的 AOF 与 RDB 怎样恢复数据？",
            answer_text=WRONG,
            score=20,
            evaluation_json={"improvements": ["两个概念说反了"]},
            quota_type="foundation",
            difficulty_level=2,
            retry_question_text="沿用原题条件，请向新同事解释 AOF 和 RDB。",
        )
        db.add(turn)
        await db.flush()
        session.blueprint_json = {
            "slots": [
                {
                    "order": 1,
                    "topic_key": turn.topic_key,
                    "question_text": turn.question_text,
                    "rubric": [{"point": "AOF", "weight": 50}, {"point": "RDB", "weight": 50}],
                }
            ]
        }
    return factory, dict(turn_id=turn.id, user_id=user.id)


async def _submit(factory, target, answer=RIGHT):
    async with factory() as db:
        return await retry.submit_retry_answer(
            db, **target, answer_text=answer, background_tasks=BackgroundTasks()
        )


async def test_identical_wrong_answer_keeps_original_score_without_new_inference(
    completed, monkeypatch
):
    factory, target = completed
    monkeypatch.setattr(
        retry, "_evaluation_provider", lambda _: pytest.fail("charged for duplicate")
    )
    comparison = (await _submit(factory, target, WRONG))["comparison"]
    assert comparison["initial_score"] == comparison["retry_score"] == 20
    assert comparison["delta"] == 0
    assert comparison["retry_evaluation"]["improvements"] == ["两个概念说反了"]
    async with factory() as db:
        evidence = json.loads((await db.scalar(select(MemorySource))).content_text)
        assert evidence["observations"][0]["score_normalized"] == 0.2


async def test_paired_grading_has_its_own_baseline_and_can_handle_empty_suggestions(
    completed, monkeypatch
):
    factory, target = completed
    model = MockLLMProvider([VALID])
    monkeypatch.setattr(retry, "_evaluation_provider", lambda _: model)
    comparison = (await _submit(factory, target))["comparison"]
    assert len(model.requests) == 1
    prompt = model.requests[0][-1]["content"]
    assert WRONG in prompt and RIGHT in prompt and "两个概念说反了" not in prompt
    assert '"weight": 50' in prompt
    schema = json.loads(model.requests[0][0]["content"].split("JSON schema:\n")[-1])
    for field in ("initial_score", "retry_score"):
        marks = schema["properties"][field]
        assert marks["minItems"] == marks["maxItems"] == 2
    assert comparison["same_scale"] == dict(
        method="model", initial_score=0, retry_score=100, delta=100
    )
    assert comparison["initial_score"] == 20 and comparison["delta"] == 100
    async with factory() as db:
        turn = await db.get(InterviewTurn, target["turn_id"])
        assert turn.score == 20 and turn.retry_score == 100 and turn.evaluation_id is None
        assert (await db.get(InterviewSession, turn.session_id)).report_json == {
            "overall_score": 20
        }


@pytest.mark.parametrize(
    ("recording", "effort", "interactive"),
    [(True, None, True), (True, "high", False), (False, None, False)],
)
async def test_only_default_recording_retry_uses_low_latency_grading(
    completed, monkeypatch, recording, effort, interactive
):
    factory, target = completed
    result = json.loads(VALID)
    if recording:
        async with factory.begin() as db:
            turn = await db.get(InterviewTurn, target["turn_id"])
            session = await db.get(InterviewSession, turn.session_id)
            session.session_kind = "real_audio_review"
            session.blueprint_json = {}
            turn.quota_type = "real_audio"
        result.update(
            initial_score="颠倒", retry_score="完整", initial_finding="矛盾", retry_finding="一致"
        )
    requests = []

    async def capture(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(result)}}]})

    monkeypatch.setattr(get_settings(), "llm_model_fast", "deepseek-flash")
    async with httpx.AsyncClient(transport=httpx.MockTransport(capture)) as http:
        provider = OpenAICompatibleProvider(
            base_url="https://api.deepseek.com",
            default_model="deepseek-flash",
            api_key="test",
            http_client=http,
            reasoning_effort=effort,
        )
        monkeypatch.setattr(retry, "_evaluation_provider", lambda _: provider)
        comparison = (await _submit(factory, target))["comparison"]
        assert not provider.uses_live_flash("deepseek-flash")

    assert comparison["retry_score"] == (90 if recording else 100)
    [payload] = requests
    assert payload["model"] == "deepseek-flash"
    if interactive:
        assert payload["thinking"] == {"type": "disabled"} and "reasoning_effort" not in payload
    else:
        assert "thinking" not in payload and payload["reasoning_effort"] == (effort or "low")


async def test_initial_and_paired_evaluations_share_one_scale(completed, monkeypatch):
    factory, target = completed
    assessment = dict(
        score="颠倒", strengths=[], improvements=[], needs_followup=False, followup_question=None
    )
    model = MockLLMProvider([json.dumps(assessment), VALID])
    monkeypatch.setattr(retry, "_evaluation_provider", lambda _: model)
    await evaluate_answer_with_llm(
        question_text="Redis 的 AOF 与 RDB 怎样恢复数据？", answer_text=WRONG, llm_provider=model
    )
    await _submit(factory, target)
    assert len(model.requests) == 2
    for messages in model.requests:
        assert messages[0]["role"] == "system"
        assert GRADING_SCALE in messages[0]["content"]
        assert WRONG not in messages[0]["content"]


async def test_weak_retry_with_empty_feedback_uses_shared_outline_once(completed, monkeypatch):
    factory, target = completed
    async with factory.begin() as db:
        turn = await db.get(InterviewTurn, target["turn_id"])
        turn.evaluation_json = {"reference_answer": RIGHT}
    output = json.loads(VALID)
    output["retry_score"] = ["半", "无"]
    model = MockLLMProvider([json.dumps(output)])
    monkeypatch.setattr(retry, "_evaluation_provider", lambda _: model)
    result = await _submit(factory, target, "我还是不理解这两种方式。")
    grade = result["comparison"]["retry_evaluation"]
    assert grade["score"] == 25 and RIGHT in grade["improvements"][0]
    assert len(model.requests) == 1


async def test_retry_cannot_borrow_positive_evidence_from_first_answer(completed, monkeypatch):
    factory, target = completed
    output = json.loads(VALID)
    output["strength_quotes"] = [WRONG]
    model = MockLLMProvider([json.dumps(output)])
    monkeypatch.setattr(retry, "_evaluation_provider", lambda _: model)
    result = await _submit(factory, target)
    assert not result["comparison"]["retry_evaluation"]["strengths"]


async def test_open_retry_uses_the_same_bands_for_both_attempts():
    output = json.loads(VALID) | {
        "initial_score": "颠倒",
        "retry_score": "完整",
        "initial_finding": "矛盾",
        "retry_finding": "一致",
    }
    provider = MockLLMProvider([json.dumps(output)])
    turn = InterviewTurn(
        question_text="解释持久化", answer_text=WRONG, retry_question_text="解释持久化"
    )
    result = await compare_attempts(provider, turn, RIGHT, [])
    assert result["same_scale"] == dict(method="model", initial_score=10, retry_score=90, delta=80)
    assert len(provider.requests) == 1


@pytest.mark.parametrize(
    "invalid", [{}, {"initial_score": ["无"]}, {"retry_score": ["全"]}, {"retry_score": 96}]
)
async def test_invalid_evaluation_is_recoverable_without_a_silent_local_grade(
    completed, monkeypatch, invalid
):
    factory, target = completed
    bad = json.loads(VALID) | invalid if invalid else {}
    model = MockLLMProvider([json.dumps(bad), VALID])
    monkeypatch.setattr(retry, "_evaluation_provider", lambda _: model)
    with pytest.raises(APIError) as error:
        await _submit(factory, target)
    assert error.value.status_code == 503 and len(model.requests) == 1
    async with factory() as db:
        turn = await db.get(InterviewTurn, target["turn_id"])
        assert turn.evaluation_id is None and turn.retry_answer_text is None
        assert await db.scalar(select(MemorySource)) is None
    assert (await _submit(factory, target))["comparison"]["retry_score"] == 100


@pytest.mark.parametrize("outcome", ["ok", "cancel", "superseded", "write_failure"])
async def test_retry_does_not_lock_the_database_or_race_with_another_request(
    completed, monkeypatch, outcome
):
    factory, target = completed
    started, resume = asyncio.Event(), asyncio.Event()

    class Paused(MockLLMProvider):
        async def complete_structured(self, *a, **kw):
            started.set()
            await resume.wait()
            return await super().complete_structured(*a, **kw)

    model = Paused([VALID])
    monkeypatch.setattr(retry, "_evaluation_provider", lambda _: model)
    task = asyncio.create_task(_submit(factory, target))
    replacement = uuid4()
    try:
        async with asyncio.timeout(3):
            await started.wait()
            with pytest.raises(APIError) as error:
                await _submit(factory, target, WRONG)
            assert error.value.status_code == 409
            if outcome == "superseded":
                async with factory.begin() as db:
                    (await db.get(InterviewTurn, target["turn_id"])).evaluation_id = replacement
        if outcome == "write_failure":

            async def fail(db, *args):
                await db.flush()
                raise RuntimeError("write failed")

            monkeypatch.setattr(retry, "_record_retry", fail)
        if outcome == "cancel":
            task.cancel()
        resume.set()
        if outcome == "ok":
            assert (await task)["comparison"]["retry_score"] == 100
        else:
            with pytest.raises(
                {
                    "cancel": asyncio.CancelledError,
                    "superseded": APIError,
                    "write_failure": RuntimeError,
                }[outcome]
            ):
                await task
        async with factory() as db:
            turn = await db.get(InterviewTurn, target["turn_id"])
            assert turn.evaluation_id == (replacement if outcome == "superseded" else None)
            assert turn.retry_score == (100 if outcome == "ok" else None)
    finally:
        resume.set()
        await asyncio.gather(task, return_exceptions=True)


async def test_bank_retry_preserves_the_actual_question_without_giving_away_rubric(
    completed, monkeypatch
):
    factory, target = completed
    async with factory.begin() as db:
        turn = await db.get(InterviewTurn, target["turn_id"])
        turn.retry_question_text = None
        session = await db.get(InterviewSession, turn.session_id)
        slot = session.blueprint_json["slots"][0]
        session.blueprint_json = {
            "slots": [{**slot, "rubric": [{"point": "私有评分细节", "weight": 100}]}]
        }
    monkeypatch.setattr(
        retry, "_evaluation_provider", lambda _: pytest.fail("unnecessary generation")
    )
    async with factory() as db:
        q = await retry.start_retry_question(db, **target)
    assert q["initial_question"] in q["retry_question_text"]
    assert "私有评分细节" not in q["retry_question_text"]


async def test_timed_out_retry_releases_turn_without_a_second_paid_request(completed, monkeypatch):
    from app.services.interview_engine import retry_evaluation, turn_progress

    timeout = retry_evaluation.GRADING_TIMEOUT_SECONDS
    assert 12 < timeout < turn_progress._LEASE_DURATION.total_seconds()
    factory, target = completed
    calls = 0

    class Delayed(MockLLMProvider):
        async def complete_structured(self, *args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                await asyncio.Event().wait()
            return await super().complete_structured(*args, **kwargs)

    provider = Delayed([VALID])
    monkeypatch.setattr(retry, "_evaluation_provider", lambda _: provider)
    monkeypatch.setattr(retry_evaluation, "GRADING_TIMEOUT_SECONDS", 0.02)
    with pytest.raises(APIError) as error:
        await _submit(factory, target)
    assert error.value.code == 50301 and calls == 1
    async with factory() as reader:
        turn = await reader.get(InterviewTurn, target["turn_id"])
        assert turn.retry_answer_text is None and turn.evaluation_id is None
        assert await reader.scalar(select(MemorySource)) is None
    monkeypatch.setattr(retry_evaluation, "GRADING_TIMEOUT_SECONDS", timeout)
    assert (await _submit(factory, target))["comparison"]["retry_score"] == 100
    assert calls == 2


@pytest.mark.parametrize(
    "finding,grade",
    [("缺项", 70), ("矛盾", 55), ("仅现状", 45), ("一致", 80)],
)
async def test_open_retry_reconciles_each_grade_with_its_own_question(finding, grade):
    output = json.loads(VALID) | {
        "initial_score": "深入",
        "initial_finding": "缺项",
        "retry_score": "含糊",
        "retry_finding": finding,
        "improvements": [],
    }
    provider = MockLLMProvider([json.dumps(output)])
    turn = InterviewTurn(
        question_text="解释持久化", answer_text=WRONG, retry_question_text="重写期间如何保留增量？"
    )
    result = await compare_attempts(provider, turn, RIGHT, [])
    assert result["score"] == grade
    assert result["same_scale"] == dict(
        method="model", initial_score=70, retry_score=grade, delta=grade - 70
    )
    assert bool(result["improvements"]) == (grade < 75)
    assert len(provider.requests) == 1
