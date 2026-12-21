from __future__ import annotations

import math
from datetime import UTC, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Application,
    AsyncJob,
    InterviewSession,
    InterviewTurn,
    JobDescription,
    KnowledgeState,
    MemorySource,
    Resume,
    User,
)
from app.services.interview_engine.blueprint import (
    allocate_quotas,
    clamp_difficulty,
    compute_strategy,
    generate_questions,
    plan_blueprint,
)
from app.services.memory_engine.observer import observe_source
from app.services.memory_engine.recompute import recompute_user_memory
from app.services.resume_revisions import make_revision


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
async def test_interview_lists_label_demo_reports_without_counting_them(
    client: AsyncClient, db_session: AsyncSession, api_user: User
) -> None:
    def session(status, report=None):
        return InterviewSession(
            user_id=api_user.id, session_kind="mock_interview", status=status, report_json=report
        )

    demo = session("completed", {"is_demo": True})
    practice = session("completed", {"is_demo": False})
    active = session("active")
    db_session.add_all([demo, practice, active])
    await db_session.commit()

    for path, key in (("/api/v1/interviews", "sessions"), ("/api/v1/interviews/sessions", "items")):
        response = await client.get(path)
        assert response.status_code == 200
        flags = {row["id"]: row["is_demo"] for row in response.json()["data"][key]}
        assert flags[str(demo.id)] is True
        assert flags[str(practice.id)] is False
        assert flags[str(active.id)] is False

    overview = (await client.get("/api/v1/dashboard/overview")).json()["data"]
    assert [row["id"] for row in overview["timeline"]] == [str(practice.id)]
    assert "已练 1 场" in overview["quick_cards"]["interviews"]["summary"]


@pytest.mark.asyncio
async def test_duplicate_answers_do_not_consume_followups(client, api_user):
    base = "/api/v1/interviews/sessions"
    data = (await client.post(base, json={"total_questions": 1})).json()["data"]
    path = f"{base}/{data['session']['id']}"
    endpoint = f"{path}/turns/{data['turns'][0]['id']}/answer"
    answer = {"answer_text": "检查索引\n查看日志"}
    assert (await client.post(endpoint, json=answer)).status_code == 200
    assert (await client.post(endpoint, json=answer)).status_code == 409
    stale = {"answer_text": "稍后到达的另一条回答", "expected_followup_index": 0}
    assert (await client.post(endpoint, json=stale)).status_code == 409
    current = {**answer, "expected_followup_index": 1}
    assert (await client.post(endpoint, json=current)).status_code == 200
    assert (await client.post(endpoint, json=current)).status_code == 409
    turn = (await client.get(path)).json()["data"]["turns"][0]
    assert len(turn["followups"]) == 2
    assert turn["answer_text"] == "\n".join([answer["answer_text"]] * 2)
    result = await client.post(endpoint, json={**answer, "expected_followup_index": 2})
    assert "event: turn_complete" in result.text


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
    assert datetime.fromisoformat(session["created_at"]).tzinfo is not None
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
    listed = await client.get("/api/v1/interviews/sessions", headers=owner_headers)
    row = listed.json()["data"]["items"][0]
    assert row["id"] == session["id"]
    assert row["session_kind"] == "mock_interview"
    assert row["created_at"] == session["created_at"]
    assert row["completed_at"] >= row["created_at"]
    overview = await client.get("/api/v1/dashboard/overview", headers=owner_headers)
    event = overview.json()["data"]["timeline"][0]
    assert event["id"] == session["id"]
    assert event["kind"] == row["session_kind"]
    assert "模拟面试" in event["title"]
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


@pytest.mark.asyncio
async def test_retry_question_and_sprint_pack_generation(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    headers = await _register_interview_user(client, "interview-sprint@example.com")
    user = await db_session.scalar(select(User).where(User.email == "interview-sprint@example.com"))
    assert user is not None
    job = JobDescription(
        user_id=user.id,
        company="Pine Labs",
        title="Backend Engineer",
        role_category="backend",
        employment_type="campus",
        raw_text="负责高可用交易缓存与 Redis 持久化方案设计。",
        parsed_requirements=[
            {
                "text": "熟悉 Redis 持久化与线上故障治理",
                "skill_tag": "Redis 持久化",
                "must_have": True,
                "type": "skill",
            }
        ],
    )
    resume = Resume(
        user_id=user.id,
        title="后端研发简历",
        content_json={
            "basics": {"name": "林知远"},
            "projects": [
                {
                    "id": "payment-cache",
                    "name": "交易缓存治理",
                    "tech_stack": ["Redis", "AOF"],
                    "bullets": [
                        {
                            "id": "impact",
                            "text": "将交易缓存 P99 延迟降低 38%，峰值达到 12000 QPS。",
                        }
                    ],
                }
            ],
        },
        style_config={"accent_color": "#0F3D3E"},
    )
    db_session.add_all([job, resume])
    await db_session.flush()
    submitted = make_revision(resume, "投递版")
    db_session.add(submitted)
    await db_session.flush()
    resume.content_json = {"projects": [{"name": "草稿", "bullets": [{"text": "提升 99%"}]}]}
    resume.version += 1
    application = Application(
        user_id=user.id,
        job_id=job.id,
        resume_id=resume.id,
        resume_revision_id=submitted.id,
        stage="interview_1",
        position_order=0,
    )
    db_session.add(application)
    await db_session.flush()
    session = InterviewSession(
        user_id=user.id,
        session_kind="mock_interview",
        application_id=application.id,
        job_id=job.id,
        resume_id=resume.id,
        interview_type="tech_1",
        days_until_interview=2,
        blueprint_json={"strategy": {"mode": "sprint"}},
        status="completed",
        total_score=52,
        verdict="needs_focus",
        report_json={"total_score": 52, "weak_topics": [{"topic_key": "redis.persistence"}]},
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
    state = KnowledgeState(
        user_id=user.id,
        topic_key="redis.persistence",
        topic_label="Redis 持久化",
        domain_group="缓存与中间件",
        mu=-1.0,
        variance=0.3,
        stability_days=60,
        mastery_score=40,
        status="gap",
        prob_below_threshold=0.9,
        direct_question_count_180d=2,
        spans_multiple_days=True,
    )
    db_session.add_all([turn, state])
    await db_session.flush()

    retry_start = await client.post(
        f"/api/v1/interviews/turns/{turn.id}/retry/start", headers=headers
    )
    assert retry_start.status_code == 200
    retry_question = retry_start.json()["data"]["retry_question_text"]
    assert retry_question != turn.question_text

    retry_submit = await client.post(
        f"/api/v1/interviews/turns/{turn.id}/retry/submit",
        headers=headers,
        json={
            "answer_text": (
                "在交易缓存项目中，我根据数据丢失窗口选择 AOF everysec，并用故障演练"
                "验证恢复时间；同时观察 P99 延迟，最终将峰值稳定在 12000 QPS。"
            )
        },
    )
    assert retry_submit.status_code == 200
    comparison = retry_submit.json()["data"]["comparison"]
    assert comparison["initial_score"] == 52
    assert comparison["retry_score"] == turn.retry_score
    assert comparison["diff_summary"]
    source = await db_session.scalar(
        select(MemorySource).where(
            MemorySource.user_id == user.id,
            MemorySource.source_type == "mock_interview",
            MemorySource.ref_id == session.id,
        )
    )
    assert source is not None
    assert "retry_score" in source.content_text
    job_record = await db_session.scalar(
        select(AsyncJob).where(
            AsyncJob.user_id == user.id,
            AsyncJob.job_type == "memory_recompute",
        )
    )
    assert job_record is not None

    generated = await client.post(f"/api/v1/sprint/{application.id}/generate", headers=headers)
    assert generated.status_code == 200
    content = generated.json()["data"]["content"]
    assert content["resume_revision_id"] == str(submitted.id)
    assert content["resume_version"] == 1
    assert "99%" not in content["resume_metrics"]
    assert any(card["topic_key"] == "redis.persistence" for card in content["rescue_cards"])
    assert any("38%" in metric for metric in content["resume_metrics"])
    assert content["top_questions"]

    fetched = await client.get(f"/api/v1/sprint/{application.id}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["data"]["content"] == content
    regenerated = await client.post(f"/api/v1/sprint/{application.id}/generate", headers=headers)
    assert regenerated.status_code == 200
    refreshed = regenerated.json()["data"]
    assert refreshed["id"] == generated.json()["data"]["id"]
    assert refreshed["content"]["generated_at"] != content["generated_at"]
    latest = await client.get(f"/api/v1/sprint/{application.id}", headers=headers)
    assert latest.json()["data"] == refreshed
    other_headers = await _register_interview_user(client, "interview-sprint-other@example.com")
    forbidden = await client.get(f"/api/v1/sprint/{application.id}", headers=other_headers)
    assert forbidden.status_code == 404
