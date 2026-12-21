from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select

from app.models import Application, InterviewSchedule, JobDescription, SprintPack, User
from app.schemas.sprint import SprintPackContent
from app.services.interview_engine.sprint_time import sprint_timing


async def test_time_and_tasks_follow_rescheduling_without_rebuilding_questions(
    client, db_session, api_user, monkeypatch
):
    job = JobDescription(
        user_id=api_user.id,
        company="样例公司",
        title="后端开发",
        role_category="backend",
        raw_text="后端开发",
        parsed_requirements=[],
    )
    other = User(email="other-time@example.org", name="其他用户", password_hash="unused")
    db_session.add_all([job, other])
    await db_session.flush()
    application = Application(user_id=api_user.id, job_id=job.id, stage="interview_1")
    db_session.add(application)
    await db_session.flush()

    now = datetime.now(UTC)

    def appointment(minutes, *, user=api_user, card=application, kind="interview"):
        start = now + timedelta(minutes=minutes)
        return InterviewSchedule(
            user_id=user.id,
            application_id=card.id if card else None,
            title="面试",
            event_type=kind,
            status="upcoming",
            start_at=start,
            end_at=start + timedelta(minutes=5),
        )

    own = appointment(30)
    later = appointment(150)
    db_session.add_all(
        [
            own,
            later,
            appointment(-10),
            appointment(10, user=other),
            appointment(12, kind="written_test"),
            appointment(20, card=None),
        ]
    )
    await db_session.commit()
    path = f"/api/v1/sprint/{application.id}"
    generated = (await client.post(f"{path}/generate")).json()["data"]
    content = generated["content"]
    assert content["hours_until_interview"] == 1
    assert datetime.fromisoformat(content["interview_at"]) == own.start_at
    plan = content["preparation_plan"]
    assert 0 < sum(step["minutes"] for step in plan) <= 25
    assert content["top_questions"][0]["topic_label"] in str(plan)

    async def unexpected(*args, **kwargs):
        raise AssertionError("Schedule changes must not regenerate questions.")

    monkeypatch.setattr("app.services.interview_engine.sprint.generate_questions", unexpected)

    async def change(status, **fields):
        edit = await client.patch(f"/api/v1/schedules/{own.id}", json={"status": status, **fields})
        assert edit.status_code == 200, edit.text
        data = (await client.get(path)).json()["data"]
        assert data["id"] == generated["id"]
        assert data["updated_at"] == generated["updated_at"]
        current = data["content"]
        assert current["top_questions"] == content["top_questions"]
        return current

    moved = now + timedelta(minutes=72)
    shifted = await change(
        "upcoming", start_at=moved.isoformat(), end_at=(moved + timedelta(minutes=20)).isoformat()
    )
    assert shifted["hours_until_interview"] == 2
    assert datetime.fromisoformat(shifted["interview_at"]) == moved
    assert shifted["preparation_plan"] != plan
    cancelled = await change("cancelled")
    assert datetime.fromisoformat(cancelled["interview_at"]) == later.start_at
    assert cancelled["hours_until_interview"] == 3

    assert (await client.delete(f"/api/v1/schedules/{later.id}")).status_code == 200
    unscheduled = (await client.get(path)).json()["data"]["content"]
    assert unscheduled["interview_at"] is None
    assert unscheduled["hours_until_interview"] is None
    assert all(step["minutes"] > 0 and step["tasks"] for step in unscheduled["preparation_plan"])
    stored = await db_session.scalar(select(SprintPack))
    assert "preparation_plan" not in stored.content_json


def test_sprint_uses_actual_minutes_for_work_and_leaves_a_join_buffer():
    now = datetime.now(UTC)
    content = SprintPackContent(
        application_id=uuid4(),
        resume_revision_id=None,
        resume_version=None,
        company="测试",
        job_title="开发",
        generated_at=now,
        top_questions=[],
        rescue_cards=[
            {
                "topic_key": "redis.persistence",
                "topic_label": "Redis 持久化",
                "status": "at_risk",
                "severity": "high",
                "tips": ["恢复", "刷盘", "日志"],
            }
        ],
        resume_metrics=[],
        reverse_questions=["主要挑战是什么？", "怎样协作？", "如何成长？"],
    )
    for minutes in [0, 1, 5, 6, 12, 19, 20, 48, 50, 54, 55, 60, 61, 720, 2880]:
        remaining = timedelta(minutes=minutes)
        timing = sprint_timing(content, now=now, remaining=remaining)
        assert timing.interview_at == now + remaining
        assert timing.hours_until_interview == (minutes + 59) // 60
        total = sum(step.minutes for step in timing.preparation_plan)
        assert total <= max(0, minutes - 5)
        if minutes > 5:
            assert total > 0
            assert "Redis 持久化" in str(timing.preparation_plan[0].tasks)
        else:
            assert timing.preparation_plan[0].title == "准备入场"
    assert len(timing.preparation_plan) == 3
    assert "主要挑战是什么？" in timing.preparation_plan[-1].tasks
