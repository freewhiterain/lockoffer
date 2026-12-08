from __future__ import annotations

from datetime import UTC, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AsyncJob, InterviewSession, InterviewTurn, MemorySource, User


async def _register_user(client: AsyncClient, email: str) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "CorrectHorse123", "name": "Retry Candidate"},
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['data']['access_token']}"}


@pytest.mark.asyncio
async def test_retry_is_owner_scoped_and_writes_memory_evidence(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    owner_headers = await _register_user(client, "retry-owner@example.com")
    other_headers = await _register_user(client, "retry-other@example.com")
    owner = await db_session.scalar(select(User).where(User.email == "retry-owner@example.com"))
    assert owner is not None
    session = InterviewSession(
        user_id=owner.id,
        session_kind="mock_interview",
        interview_type="tech_1",
        days_until_interview=2,
        blueprint_json={"strategy": {"mode": "sprint"}},
        status="completed",
        total_score=52,
        verdict="needs_focus",
        report_json={"total_score": 52},
        completed_at=datetime.now(UTC),
    )
    db_session.add(session)
    await db_session.flush()
    turn = InterviewTurn(
        session_id=session.id,
        turn_index=1,
        quota_type="memory",
        topic_key="redis.persistence",
        difficulty_level=2,
        question_text="请结合真实项目说明 Redis 持久化策略的选择、恢复边界与延迟取舍。",
        followups_json=[],
        answer_text="我会开启 AOF。",
        score=52,
        evaluation_json={"score": 52, "improvements": ["补充线上验证数据"]},
    )
    db_session.add(turn)
    await db_session.flush()

    hidden = await client.post(
        f"/api/v1/interviews/turns/{turn.id}/retry/start", headers=other_headers
    )
    assert hidden.status_code == 404
    started = await client.post(
        f"/api/v1/interviews/turns/{turn.id}/retry/start", headers=owner_headers
    )
    assert started.status_code == 200
    retry_question = started.json()["data"]["retry_question_text"]
    assert retry_question != turn.question_text

    submitted = await client.post(
        f"/api/v1/interviews/turns/{turn.id}/retry/submit",
        headers=owner_headers,
        json={
            "answer_text": (
                "在交易缓存项目中，我根据数据丢失窗口选择 AOF everysec，并用故障演练"
                "验证恢复时间；同时观察 P99 延迟，最终将峰值稳定在 12000 QPS。"
            )
        },
    )
    assert submitted.status_code == 200
    comparison = submitted.json()["data"]["comparison"]
    assert comparison["initial_score"] == 52
    assert comparison["retry_score"] == turn.retry_score
    assert comparison["diff_summary"]

    repeated = await client.post(
        f"/api/v1/interviews/turns/{turn.id}/retry/submit",
        headers=owner_headers,
        json={"answer_text": "补充另一个真实项目中的方案判断、线上验证和最终结果。"},
    )
    assert repeated.status_code == 409
    source = await db_session.scalar(
        select(MemorySource).where(
            MemorySource.user_id == owner.id,
            MemorySource.source_type == "mock_interview",
            MemorySource.ref_id == session.id,
        )
    )
    assert source is not None
    assert "retry_score" in source.content_text
    job = await db_session.scalar(
        select(AsyncJob).where(
            AsyncJob.user_id == owner.id,
            AsyncJob.job_type == "memory_recompute",
        )
    )
    assert job is not None
