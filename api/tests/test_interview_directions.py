from collections import Counter

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Application, JobDescription, User
from app.schemas.interviews import InterviewSessionCreateBody
from app.services.interview_engine.blueprint import generate_questions, plan_blueprint
from app.services.interview_engine.directions import match_role
from app.services.interview_engine.sessions import create_interview_session
from app.services.memory_engine.taxonomy import TAXONOMY

SESSIONS = "/api/v1/interviews/sessions"


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Java 后端研发", "backend"),
        ("前端工程师", "frontend"),
        ("产品经理", "pm"),
        ("ai_agent", "algorithm"),
        ("AI 产品经理", "pm"),
        ("数据分析师", "data"),
        ("UX设计师", "design"),
        ("用户运营", "ops"),
        ("其他", None),
    ],
)
def test_direction_aliases(title: str, expected: str | None) -> None:
    assert match_role(title) == expected


@pytest.mark.parametrize("role", sorted({t.role_category for t in TAXONOMY.values()}))
async def test_each_direction_can_fill_a_full_round_without_foreign_gaps(role: str) -> None:
    plan = plan_blueprint(
        candidates={"memory": [{"topic_key": "mysql.index", "quota_type": "memory"}]},
        total_questions=12,
        days_until=2,
        role_category=role,
    )
    assert len(plan.slots) == 12
    assert all(TAXONOMY[s.topic_key].role_category in {role, "behavior"} for s in plan.slots)
    assert any(TAXONOMY[s.topic_key].role_category == role for s in plan.slots)
    assert len({q.question_text for q in await generate_questions(plan.slots)}) == 12


async def _account(client: AsyncClient, role: str) -> dict[str, str]:
    res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "direction@example.com",
            "name": "测试用户",
            "password": "TestDirection123",
            "target_role": role,
        },
    )
    assert res.status_code == 201
    return {"Authorization": "Bearer " + res.json()["data"]["access_token"]}


async def test_initial_pm_round_and_hr_sprint(client: AsyncClient) -> None:
    headers = await _account(client, "产品经理")
    response = await client.post(SESSIONS, headers=headers, json={"total_questions": 5})
    assert response.status_code == 201
    data = response.json()["data"]
    assert data["session"]["session_kind"] == "mock_interview"
    plan = data["session"]["blueprint"]
    assert plan["role_category"] == "pm"
    assert plan["role_source"] == "profile"
    assert any(turn["topic_key"].startswith("pm.") for turn in data["turns"])
    assert all(slot["selection_reason"] for slot in plan["slots"])
    assert plan["coverage"]["distinct_topics"] == 5
    assert Counter(plan["coverage"]["by_quota"]) == Counter(
        turn["quota_type"] for turn in data["turns"]
    )

    hr = await client.post(
        SESSIONS,
        headers=headers,
        json={"interview_type": "hr", "days_until_interview": 2, "total_questions": 12},
    )
    assert hr.status_code == 201
    turns = hr.json()["data"]["turns"]
    assert all(turn["topic_key"].startswith("beh.") for turn in turns)
    assert len({turn["question_text"] for turn in turns}) == 12


async def test_job_overrides_profile_and_unrecognized_roles_have_a_safe_fallback(
    db_session: AsyncSession,
) -> None:
    user = User(email="test@example.org", password_hash="hash", name="测试", target_role="其他")
    db_session.add(user)
    await db_session.flush()
    session, turns = await create_interview_session(
        db_session, user=user, body=InterviewSessionCreateBody()
    )
    assert session.blueprint_json["role_source"] == "general"
    assert session.blueprint_json["role_note"]
    assert all(turn.topic_key.startswith("beh.") for turn in turns)

    user.target_role = "后端研发"
    user.target_level = "senior"
    job = JobDescription(
        title="前端工程师",
        role_category="未分类",
        user_id=user.id,
        employment_type="full_time",
        raw_text="React",
        parsed_requirements=[{"skill_tag": "react.concurrent", "must_have": True}],
        company="测试",
    )
    db_session.add(job)
    await db_session.flush()
    application = Application(user_id=user.id, job_id=job.id, stage="applied")
    db_session.add(application)
    await db_session.flush()
    session, turns = await create_interview_session(
        db_session, user=user, body=InterviewSessionCreateBody(application_id=application.id)
    )
    assert session.blueprint_json["role_source"] == "job"
    assert session.blueprint_json["role_category"] == "frontend"
    assert any(t.topic_key == "react.concurrent" and t.quota_type == "jd" for t in turns)
    assert all(t.difficulty_level == 3 for t in turns)

    job.employment_type = "internship"
    session, turns = await create_interview_session(
        db_session, user=user, body=InterviewSessionCreateBody(application_id=application.id)
    )
    assert all(t.difficulty_level == 1 for t in turns)


def test_repeat_round_rotates_recent_foundations() -> None:
    plan = plan_blueprint(candidates={}, total_questions=5)
    previous = {slot.topic_key for slot in plan.slots}
    next_plan = plan_blueprint(candidates={}, total_questions=5, recent_topics=list(previous))
    assert not previous.intersection(slot.topic_key for slot in next_plan.slots)
