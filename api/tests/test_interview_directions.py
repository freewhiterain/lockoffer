from collections import Counter

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Application, JobDescription, User
from app.schemas.interviews import InterviewSessionCreateBody
from app.services.interview_engine.blueprint import generate_questions, plan_blueprint
from app.services.interview_engine.directions import match_role
from app.services.interview_engine.question_bank import upsert_question_bank_items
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


async def test_explicit_focus_topics_are_guaranteed_and_traceable(client: AsyncClient) -> None:
    headers = await _account(client, "产品经理")
    requested = ["react.concurrent", "beh.motivation"]
    response = await client.post(
        SESSIONS,
        headers=headers,
        json={"total_questions": 4, "focus_topic_keys": requested},
    )
    assert response.status_code == 201
    data = response.json()["data"]
    plan = data["session"]["blueprint"]
    assert plan["role_category"] == "frontend"
    assert plan["role_source"] == "focus"
    assert plan["coverage"]["focus_topic_keys"] == requested
    assert plan["coverage"]["focus_share"] == 0.5
    assert sum(plan["quotas"].values()) == 4
    assert len(data["turns"]) == 4
    assert [t["topic_key"] for t in data["turns"][:2]] == requested
    assert [s["is_focus"] for s in plan["slots"]] == [True, True, False, False]
    assert all(s["selection_reason"] == "本场指定考点" for s in plan["slots"][:2])
    assert all(t["topic_key"] not in requested for t in data["turns"][2:])

    explicit = await client.post(
        SESSIONS,
        headers=headers,
        json={"total_questions": 1, "role_category": "data"},
    )
    assert explicit.status_code == 201
    detail = explicit.json()["data"]
    assert detail["session"]["blueprint"]["role_source"] == "explicit"
    assert detail["turns"][0]["topic_key"].startswith("data.")


async def test_invalid_focus_requests_are_rejected_with_explanations(client: AsyncClient) -> None:
    headers = await _account(client, "前端工程师")
    for body, reason in [
        ({"focus_topic_keys": ["react.fake"]}, "有效考点"),
        ({"focus_topic_keys": ["react.concurrent"] * 2}, "重复"),
        ({"focus_topic_keys": ["react.testing", "react.concurrent"], "total_questions": 1}, "题数"),
        ({"focus_topic_keys": ["react.concurrent"], "interview_type": "hr"}, "行为考点"),
    ]:
        response = await client.post(SESSIONS, headers=headers, json=body)
        assert response.status_code == 400
        assert reason in response.json()["message"]


async def test_single_topic_practice_uses_only_matching_difficulty(
    db_session: AsyncSession,
) -> None:
    user = User(
        email="focus@example.org", name="专项训练", password_hash="hash", target_level="campus"
    )
    db_session.add(user)
    await db_session.flush()
    prompt = "React 并发渲染时，如何让用户输入保持响应，并延后次要组件的更新？"
    item = {"topic_key": "react.concurrent", "difficulty_level": 3, "question_text": prompt}
    await upsert_question_bank_items(db_session, [item])
    body = InterviewSessionCreateBody(total_questions=1, focus_topic_keys=["react.concurrent"])
    session, turns = await create_interview_session(db_session, user=user, body=body)
    assert session.blueprint_json["coverage"]["bank_questions"] == 0
    assert turns[0].difficulty_level == 1
    assert turns[0].question_text != prompt

    user.target_level = "senior"
    session, turns = await create_interview_session(db_session, user=user, body=body)
    plan = session.blueprint_json
    assert plan["coverage"]["bank_questions"] == 1
    assert plan["coverage"]["focus_share"] == 1
    assert plan["slots"][0]["bank_question_id"]
    assert turns[0].question_text == prompt


async def test_question_and_retry_use_strong_profile_with_one_shared_system_model(
    api_user, db_session, monkeypatch
):
    from app.core.config import get_settings
    from app.providers.llm import OpenAICompatibleProvider
    from app.services.interview_engine.retry import _generate_retry_question
    from app.services.interview_engine.sessions import _evaluation_provider

    calls = []
    topic = "redis.persistence"
    label = TAXONOMY[topic].topic_label
    first = f"关于{label}，如果服务发生意外重启，你会如何选择合适的恢复方案？"
    retry = f"关于{label}，你会如何测试不同写入策略对恢复时长的实际影响？"

    async def capture(self, messages, *, response_model, model, **kwargs):
        calls.append((response_model.__name__, model))
        if response_model.__name__ == "QuestionBatch":
            return response_model(questions=[dict(order=1, topic_key=topic, question_text=first)])
        return response_model(question_text=retry)

    monkeypatch.setattr(OpenAICompatibleProvider, "complete_structured", capture)
    monkeypatch.setattr(get_settings(), "llm_model_fast", "shared")
    monkeypatch.setattr(get_settings(), "llm_model_strong", "shared")
    profile = dict(
        id="mine", base_url="https://test.invalid", model_fast="quick", model_strong="deep"
    )
    api_user.preferences = {"_llm_config": {"active_profile_id": "mine", "profiles": [profile]}}
    session, (turn,) = await create_interview_session(
        db_session,
        user=api_user,
        body=InterviewSessionCreateBody(total_questions=1, focus_topic_keys=[topic]),
    )
    assert turn.question_text == first
    turn.answer_text = "先确认上次快照时间。"
    question = await _generate_retry_question(
        turn, session, provider=_evaluation_provider(api_user)
    )
    assert question == retry
    assert calls == [("QuestionBatch", "deep"), ("RetryQuestion", "deep")]
