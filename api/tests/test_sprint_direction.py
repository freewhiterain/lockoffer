import asyncio

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models import Application, JobDescription, KnowledgeState, SprintPack, User
from app.services.interview_engine import sprint
from app.services.memory_engine.taxonomy import TAXONOMY


async def test_concurrent_first_publish_and_failure_leave_one_role_specific_pack(
    test_engine, monkeypatch
):
    factory = async_sessionmaker(test_engine, expire_on_commit=False)
    async with factory.begin() as db:
        user = User(email="sprint@example.org", name="测试", password_hash="unused")
        db.add(user)
        await db.flush()
        job = JobDescription(
            user_id=user.id,
            title="产品经理",
            role_category="other",
            company="测试",
            raw_text="设计产品功能",
            parsed_requirements=[],
        )
        db.add(job)
        await db.flush()
        application = Application(user_id=user.id, job_id=job.id, stage="interview_1")
        db.add(application)
        db.add(
            KnowledgeState(
                user_id=user.id,
                topic_key="redis.persistence",
                topic_label="Redis 持久化",
                domain_group="缓存",
                status="gap",
                mastery_score=30,
                prob_below_threshold=0.9,
            )
        )
    ids = {"application_id": application.id, "user_id": user.id}

    original = sprint.generate_questions
    barrier = asyncio.Barrier(2)

    async def together(slots):
        questions = await original(slots)
        await asyncio.wait_for(barrier.wait(), timeout=5)
        return questions

    monkeypatch.setattr(sprint, "generate_questions", together)

    async def publish():
        async with factory.begin() as db:
            return await sprint.generate_sprint_pack(db, **ids)

    first, second = await asyncio.gather(publish(), publish())
    assert first.id == second.id
    async with factory() as db:
        assert await db.scalar(select(func.count()).select_from(SprintPack)) == 1
        active = await sprint.get_sprint_pack(db, **ids)
        previous = active.content_json
        assert not previous["rescue_cards"]
        assert {TAXONOMY[q["topic_key"]].role_category for q in previous["top_questions"]} == {
            "pm",
            "behavior",
        }

    async def fail(slots):
        raise RuntimeError("generate failed")

    monkeypatch.setattr(sprint, "generate_questions", fail)
    with pytest.raises(RuntimeError, match="generate failed"):
        await publish()
    async with factory() as db:
        assert (await sprint.get_sprint_pack(db, **ids)).content_json == previous
