from __future__ import annotations

import math

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AsyncJob, KnowledgeState, MemorySource, User
from app.services.interview_engine.blueprint import (
    allocate_quotas,
    clamp_difficulty,
    compute_strategy,
    generate_questions,
    plan_blueprint,
)
from app.services.memory_engine.observer import observe_source
from app.services.memory_engine.recompute import recompute_user_memory


def _candidate(
    key: str,
    bucket: str,
    *,
    experience_id: str | None = None,
) -> dict[str, str | None]:
    return {
        "topic_key": key,
        "topic_label": key.replace(".", " ").title(),
        "domain_group": "engineering",
        "quota_type": bucket,
        "experience_id": experience_id,
        "resume_excerpt": "",
        "jd_excerpt": "",
        "previous_weakness": "",
    }


def test_strategy_formula_by_days_until_interview() -> None:
    assert compute_strategy(None) == {
        "days_until": 21,
        "target_weight": 1.446,
        "exploration": 1.0,
        "mode": "explore",
    }
    assert compute_strategy(7)["exploration"] == 0.5
    sprint = compute_strategy(2)
    assert sprint["exploration"] == 0.0
    assert sprint["mode"] == "sprint"
    assert sprint["target_weight"] > 2.6
    assert math.isclose(sprint["target_weight"], 1 + 2 * math.exp(-2 / 14), abs_tol=0.001)


def test_largest_remainder_quota_allocation() -> None:
    for total in (6, 8, 5):
        quotas = allocate_quotas(total)
        assert sum(quotas.values()) == total
        assert set(quotas) == {"memory", "jd", "foundation", "resume", "behavior"}
    assert allocate_quotas(6) == {
        "memory": 2,
        "jd": 1,
        "foundation": 1,
        "resume": 1,
        "behavior": 1,
    }


def test_fallback_chain_for_brand_new_user() -> None:
    plan = plan_blueprint(
        candidates={
            "memory": [],
            "jd": [],
            "foundation": [
                _candidate("mysql.index", "foundation"),
                _candidate("redis.persistence", "foundation"),
                _candidate("kafka.idempotency", "foundation"),
            ],
            "resume": [_candidate("beh.project_ownership", "resume", experience_id="exp-1")],
            "behavior": [
                _candidate("beh.tradeoff", "behavior"),
                _candidate("beh.troubleshoot", "behavior"),
            ],
        },
        total_questions=6,
        employment_type="campus",
    )
    assert len(plan.slots) == 6
    assert [slot.order for slot in plan.slots] == list(range(1, 7))
    assert all(slot.quota_type in {"jd", "foundation", "resume", "behavior"} for slot in plan.slots)
    assert {slot.topic_key for slot in plan.slots}


def test_resume_experience_cap_max_two() -> None:
    plan = plan_blueprint(
        candidates={
            "memory": [],
            "jd": [],
            "foundation": [_candidate("mysql.index", "foundation")],
            "resume": [
                _candidate("beh.project_ownership", "resume", experience_id="exp-1"),
                _candidate("beh.tradeoff", "resume", experience_id="exp-1"),
                _candidate("beh.troubleshoot", "resume", experience_id="exp-1"),
                _candidate("beh.conflict", "resume", experience_id="exp-2"),
                _candidate("beh.motivation", "resume", experience_id="exp-2"),
                _candidate("arch.system_design", "resume", experience_id="exp-2"),
            ],
            "behavior": [_candidate("beh.motivation", "behavior")],
        },
        total_questions=8,
        employment_type="campus",
    )
    resume_slots = [slot for slot in plan.slots if slot.quota_type == "resume"]
    assert resume_slots
    assert (
        max(
            sum(slot.experience_id == experience_id for slot in resume_slots)
            for experience_id in {slot.experience_id for slot in resume_slots}
        )
        <= 2
    )
    assert len(plan.slots) == 8


def test_difficulty_clamping_by_level() -> None:
    assert clamp_difficulty("intern", requested=3, quota_type="foundation") == 1
    assert clamp_difficulty("campus", requested=2, quota_type="memory") == 1
    assert clamp_difficulty("junior", requested=3, quota_type="jd") == 2
    assert clamp_difficulty("senior", requested=1, quota_type="foundation") == 3


@pytest.mark.asyncio
async def test_llm_question_generation_failure_uses_fallback_bank() -> None:
    class FailingProvider:
        async def complete_structured(self, *args, **kwargs):
            raise TimeoutError("model timeout")

    slots = [
        {
            "order": 1,
            "quota_type": "memory",
            "topic_key": "redis.persistence",
            "topic_label": "Redis 持久化",
            "difficulty_level": 2,
            "resume_excerpt": "",
            "jd_excerpt": "",
            "previous_weakness": "",
        }
    ]
    questions = await generate_questions(slots, provider=FailingProvider())
    assert len(questions) == 1
    assert questions[0].topic_key == "redis.persistence"
    assert 20 <= len(questions[0].question_text) <= 160


async def _register_interview_user(client: AsyncClient, email: str) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "CorrectHorse123", "name": email.split("@")[0]},
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['data']['access_token']}"}


@pytest.mark.asyncio
async def test_interview_session_lifecycle_followups_and_memory_writeback(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    owner_headers = await _register_interview_user(client, "interview-owner@example.com")
    other_headers = await _register_interview_user(client, "interview-other@example.com")
    created = await client.post(
        "/api/v1/interviews/sessions",
        headers=owner_headers,
        json={"total_questions": 1, "interview_type": "tech_1", "days_until_interview": 2},
    )
    assert created.status_code == 201
    session = created.json()["data"]["session"]
    turn = created.json()["data"]["turns"][0]
    assert session["status"] == "active"
    assert turn["topic_key"]

    private = await client.get(
        f"/api/v1/interviews/sessions/{session['id']}", headers=other_headers
    )
    assert private.status_code == 404

    answers = [
        "Redis 有数据",
        "也可以做持久化",
        (
            "线上交易缓存会先定义最多丢失的数据窗口，再结合 AOF everysec、主从复制和"
            "故障切换演练验证恢复时间，同时监控 P99 写延迟。"
        ),
    ]
    for index, expected in enumerate(("followup", "followup", "turn_complete")):
        response = await client.post(
            f"/api/v1/interviews/sessions/{session['id']}/turns/{turn['id']}/answer",
            headers=owner_headers,
            json={"answer_text": answers[index]},
        )
        assert response.status_code == 200
        assert f"event: {expected}" in response.text

    finished = await client.post(
        f"/api/v1/interviews/sessions/{session['id']}/finish", headers=owner_headers
    )
    assert finished.status_code == 200
    report = finished.json()["data"]["report"]
    assert 0 <= report["total_score"] <= 100
    assert report["topic_radar"][0]["topic_key"] == turn["topic_key"]
    source = await db_session.scalar(
        select(MemorySource).where(
            MemorySource.source_type == "mock_interview",
        )
    )
    assert source is not None
    assert "answer_eval" in source.content_text
    job = await db_session.scalar(select(AsyncJob).where(AsyncJob.job_type == "memory_recompute"))
    assert job is not None
    owner = await db_session.scalar(select(User).where(User.email == "interview-owner@example.com"))
    assert owner is not None
    observations = await observe_source(db_session, source)
    assert len(observations) == 1
    await recompute_user_memory(db_session, user_id=owner.id)
    state = await db_session.scalar(
        select(KnowledgeState).where(
            KnowledgeState.user_id == owner.id,
            KnowledgeState.topic_key == turn["topic_key"],
        )
    )
    assert state is not None
    assert state.direct_question_count_180d == pytest.approx(0.8)
    assert state.status == "unassessed"


@pytest.mark.asyncio
async def test_skip_marks_turn_and_advances_to_next_question(client: AsyncClient) -> None:
    headers = await _register_interview_user(client, "interview-skip@example.com")
    created = await client.post(
        "/api/v1/interviews/sessions",
        headers=headers,
        json={"total_questions": 2, "days_until_interview": 21},
    )
    assert created.status_code == 201
    session = created.json()["data"]["session"]
    first_turn, second_turn = created.json()["data"]["turns"]

    skipped = await client.post(
        f"/api/v1/interviews/sessions/{session['id']}/turns/{first_turn['id']}/skip",
        headers=headers,
    )
    data = skipped.json()["data"]
    assert data["skipped"] is True
    assert data["current_turn_id"] == second_turn["id"]

    repeated = await client.post(
        f"/api/v1/interviews/sessions/{session['id']}/turns/{first_turn['id']}/skip",
        headers=headers,
    )
    assert repeated.status_code == 409
