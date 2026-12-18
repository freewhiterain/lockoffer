from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Application,
    AsyncJob,
    InterviewSchedule,
    InterviewSession,
    InterviewTurn,
    JobDescription,
    MemorySource,
)

SESSIONS = "/api/v1/interviews/sessions"


pytestmark = pytest.mark.usefixtures("api_user")


def _assert_error(response: Response, status: int, code: int) -> None:
    assert response.status_code == status, response.text
    error = response.json()
    assert error["code"] == code
    assert error["message"] and error["request_id"]


async def _assert_no_learning_writes(db: AsyncSession) -> None:
    assert await db.scalar(select(MemorySource.id).limit(1)) is None
    assert await db.scalar(select(AsyncJob.id).limit(1)) is None


@pytest.mark.parametrize(
    ("interview_scheduled", "override", "days", "mode"),
    [
        (True, None, 7, "balanced"),
        (False, None, 21, "explore"),
        (True, 2, 2, "sprint"),
    ],
    ids=["notice-before-interview", "notice-only", "explicit-deadline"],
)
async def test_creation_ignores_result_notices_when_selecting_strategy(
    client, db_session, api_user, interview_scheduled, override, days, mode
):
    job = JobDescription(
        user_id=api_user.id,
        company="测试公司",
        title="后端研发",
        role_category="backend",
        raw_text="服务端开发",
        parsed_requirements=[],
    )
    db_session.add(job)
    await db_session.flush()
    application = Application(user_id=api_user.id, job_id=job.id, stage="interview_1")
    db_session.add(application)
    await db_session.flush()
    now = datetime.now(UTC)
    events = [("result_notice", 3)]
    if interview_scheduled:
        events.extend([("interview", 24 * 7 + 12), ("interview", 24 * 18 + 12)])
    for event_type, hours in events:
        start = now + timedelta(hours=hours)
        db_session.add(
            InterviewSchedule(
                user_id=api_user.id,
                application_id=application.id,
                title=event_type,
                event_type=event_type,
                start_at=start,
                end_at=start + timedelta(hours=1),
            )
        )
    await db_session.commit()
    payload = {"application_id": str(application.id), "days_until_interview": override}
    response = await client.post(SESSIONS, json=payload)
    assert response.status_code == 201
    session = response.json()["data"]["session"]
    assert session["days_until_interview"] == days
    strategy = session["blueprint"]["strategy"]
    assert (strategy["days_until"], strategy["mode"]) == (days, mode)
    stored = await db_session.get(InterviewSession, UUID(session["id"]), populate_existing=True)
    assert stored.days_until_interview == days
    assert stored.blueprint_json["strategy"] == strategy


@pytest.mark.parametrize("field", ["application_id", "resume_id"])
async def test_stale_link_is_rejected_instead_of_starting_unrelated_session(
    client, db_session, field
):
    response = await client.post(SESSIONS, json={field: str(uuid4())})
    _assert_error(response, 404, 40401)
    assert await db_session.scalar(select(InterviewSession.id).limit(1)) is None
    assert await db_session.scalar(select(InterviewTurn.id).limit(1)) is None
    await _assert_no_learning_writes(db_session)


@pytest.fixture
async def practice(client: AsyncClient) -> dict:
    response = await client.post(SESSIONS, json={"total_questions": 2})
    assert response.status_code == 201
    data = response.json()["data"]
    assert data["session"]["application_id"] is None
    assert data["session"]["resume_id"] is None
    assert data["session"]["days_until_interview"] == 21
    return data


async def _assert_unchanged(client: AsyncClient, db: AsyncSession, snapshot: dict) -> None:
    await db.flush()
    db.expire_all()
    response = await client.get(f"{SESSIONS}/{snapshot['session']['id']}")
    assert response.status_code == 200
    assert response.json()["data"] == snapshot
    await _assert_no_learning_writes(db)


async def test_active_practice_rejects_report_checklist_and_retry(client, db_session, practice):
    path = f"{SESSIONS}/{practice['session']['id']}"
    _assert_error(await client.get(f"{path}/report"), 409, 40901)
    checklist = await client.post(f"{path}/post-checklist", json={"asked_topics": ["mysql.index"]})
    _assert_error(checklist, 404, 40401)
    retry = f"/api/v1/interviews/turns/{practice['turns'][0]['id']}/retry"
    _assert_error(await client.post(f"{retry}/start"), 409, 40901)
    submit = await client.post(f"{retry}/submit", json={"answer_text": "尚未完成本场面试"})
    _assert_error(submit, 409, 40901)
    await _assert_unchanged(client, db_session, practice)


async def test_rejected_answers_do_not_advance_or_mutate_turns(client, db_session, practice):
    path = f"{SESSIONS}/{practice['session']['id']}/turns"
    first, second = practice["turns"]
    blank = await client.post(f"{path}/{first['id']}/answer", json={"answer_text": " \t "})
    _assert_error(blank, 400, 40001)
    for turn_id, status, code in [(uuid4(), 404, 40401), (second["id"], 409, 40901)]:
        turn = f"{path}/{turn_id}"
        _assert_error(
            await client.post(f"{turn}/answer", json={"answer_text": "提前答题"}), status, code
        )
        _assert_error(await client.post(f"{turn}/skip"), status, code)
    await _assert_unchanged(client, db_session, practice)


async def test_repeated_answer_cannot_overwrite_score_or_advance_again(
    client, db_session, practice
):
    path = f"{SESSIONS}/{practice['session']['id']}"
    first, second = practice["turns"]
    url = f"{path}/turns/{first['id']}/answer"
    answer = (
        "我负责交易系统的数据库性能治理，先用慢查询日志确认瓶颈，再分析执行计划优化组合索引，"
        "最后通过压测和线上指标对比验证效果。"
    )
    accepted = await client.post(url, json={"answer_text": answer})
    assert accepted.status_code == 200
    assert "event: turn_complete" in accepted.text
    snapshot = (await client.get(path)).json()["data"]
    assert snapshot["current_turn_id"] == second["id"]
    assert snapshot["turns"][0]["answer_text"] == answer
    assert snapshot["turns"][0]["score"] is not None
    _assert_error(await client.post(url, json={"answer_text": "再次提交"}), 409, 40901)
    await _assert_unchanged(client, db_session, snapshot)


async def test_finished_session_rejects_further_answers_and_skips(client, db_session, practice):
    path = f"{SESSIONS}/{practice['session']['id']}"
    assert (await client.post(f"{path}/finish")).status_code == 200
    snapshot = (await client.get(path)).json()["data"]
    assert snapshot["session"]["status"] == "completed"
    turn = f"{path}/turns/{practice['turns'][0]['id']}"
    _assert_error(
        await client.post(f"{turn}/answer", json={"answer_text": "迟到的回答"}), 409, 40901
    )
    _assert_error(await client.post(f"{turn}/skip"), 409, 40901)
    await _assert_unchanged(client, db_session, snapshot)


@pytest.mark.parametrize(
    ("kind", "status"), [("mock_interview", "cancelled"), ("real_audio_review", "processing")]
)
async def test_finish_rejects_cancelled_or_recorded_sessions(
    client, db_session, api_user, kind, status
):
    session = InterviewSession(user_id=api_user.id, session_kind=kind, status=status)
    db_session.add(session)
    await db_session.commit()
    _assert_error(await client.post(f"{SESSIONS}/{session.id}/finish"), 409, 40901)
    await db_session.refresh(session)
    assert session.status == status
    assert session.report_json is None and session.completed_at is None
    await _assert_no_learning_writes(db_session)


async def test_stale_skip_cannot_consume_new_followup(client, practice):
    path = f"{SESSIONS}/{practice['session']['id']}"
    turn = f"{path}/turns/{practice['current_turn_id']}"
    step = {"expected_followup_index": 0}
    first = await client.post(f"{turn}/answer", json={**step, "answer_text": "先检查索引"})
    assert "event: followup" in first.text
    snapshot = (await client.get(path)).json()["data"]
    _assert_error(await client.post(f"{turn}/skip", json=step), 409, 40901)
    for bad in (-1, 3, False, None):
        response = await client.post(f"{turn}/skip", json={"expected_followup_index": bad})
        _assert_error(response, 400, 40001)
    assert (await client.get(path)).json()["data"] == snapshot
    skipped = await client.post(f"{turn}/skip", json={"expected_followup_index": 1})
    assert skipped.json()["data"]["skipped"] is True
