import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.responses import APIError
from app.models import Application, JobDescription, KnowledgeState, Resume, SprintPack, User
from app.services.interview_engine import sprint
from app.services.memory_engine.taxonomy import TAXONOMY
from app.services.resume_revisions import make_revision


async def _application_with_draft(db, user):
    job = JobDescription(
        user_id=user.id,
        title="后端工程师",
        role_category="backend",
        company="测试",
        raw_text="服务端研发",
        parsed_requirements=[],
    )
    resume = Resume(
        user_id=user.id, title="简历", content_json={"summary": "节省 31%"}, style_config={}
    )
    db.add_all([job, resume])
    await db.flush()
    submitted = make_revision(resume, "投递稿")
    resume.version += 1
    resume.content_json = {"summary": "节省 52%"}
    draft = make_revision(resume, "编辑稿")
    db.add_all([submitted, draft])
    await db.flush()
    application = Application(
        user_id=user.id,
        job_id=job.id,
        stage="interview_1",
        resume_id=resume.id,
        resume_revision_id=submitted.id,
    )
    db.add(application)
    await db.flush()
    return application, draft


async def test_schedule_and_pack_follow_only_confirmed_revisions(client, db_session, api_user):
    application, draft = await _application_with_draft(db_session, api_user)
    path = f"/api/v1/sprint/{application.id}"
    start = datetime.now(UTC) + timedelta(days=1)
    end = start + timedelta(hours=1)
    event = await client.post(
        "/api/v1/schedules",
        json={
            "application_id": str(application.id),
            "event_type": "interview",
            "title": "面试",
            "start_at": start.isoformat(),
            "end_at": end.isoformat(),
        },
    )
    assert event.status_code == 201
    assert not event.json()["data"]["has_sprint_pack"]

    async def check_availability(expected):
        schedules = await client.get(
            "/api/v1/schedules", params={"from": start.isoformat(), "to": end.isoformat()}
        )
        assert schedules.json()["data"][0]["has_sprint_pack"] is (expected is not None)
        cached = await client.get(path)
        if expected is None:
            assert cached.status_code == 404
            assert "还没有生成" in cached.json()["message"]
        else:
            assert cached.status_code == 200
            assert cached.json()["data"] == expected

    original = (await client.post(f"{path}/generate")).json()["data"]
    assert original["content"]["resume_metrics"] == ["31%"]
    await check_availability(original)

    application.resume_revision_id = draft.id
    await db_session.commit()
    await check_availability(None)
    refreshed = (await client.post(f"{path}/generate")).json()["data"]
    assert refreshed["id"] == original["id"]
    assert refreshed["content"]["resume_metrics"] == ["52%"]
    assert refreshed["content"]["resume_revision_id"] == str(draft.id)
    assert refreshed["content"]["resume_version"] == 2
    await check_availability(refreshed)

    # A historical resume ID alone gives no evidence of the submitted version.
    application.resume_revision_id = None
    await db_session.commit()
    await check_availability(None)
    unknown = (await client.post(f"{path}/generate")).json()["data"]
    assert unknown["content"]["resume_metrics"] == []
    assert unknown["content"]["resume_revision_id"] is None
    assert unknown["content"]["resume_version"] is None
    await check_availability(unknown)

    pack = await db_session.scalar(select(SprintPack))
    pack.content_json = {**pack.content_json, "resume_metrics": ["52%"]}
    await db_session.commit()
    await check_availability(None)

    # Even an unbound application must not expose a pre-versioning cached pack.
    application.resume_id = None
    legacy = {**pack.content_json, "resume_metrics": []}
    del legacy["resume_revision_id"], legacy["resume_version"]
    pack.content_json = legacy
    await db_session.commit()
    await check_availability(None)
    unbound = (await client.post(f"{path}/generate")).json()["data"]
    assert unbound["content"]["resume_metrics"] == []
    await check_availability(unbound)


async def test_sprint_and_schedule_reject_a_revised_job_or_a_legacy_pack(
    client, db_session, api_user
):
    application, _ = await _application_with_draft(db_session, api_user)
    path = f"/api/v1/sprint/{application.id}"
    start = datetime.now(UTC) + timedelta(days=1)
    end = start + timedelta(hours=1)
    event = await client.post(
        "/api/v1/schedules",
        json={
            "application_id": str(application.id),
            "event_type": "interview",
            "title": "技术面试",
            "start_at": start.isoformat(),
            "end_at": end.isoformat(),
        },
    )
    assert event.status_code == 201

    async def availability(expected):
        cached = await client.get(path)
        assert cached.status_code == (200 if expected else 404)
        schedules = await client.get(
            "/api/v1/schedules", params={"from": start.isoformat(), "to": end.isoformat()}
        )
        assert schedules.json()["data"][0]["has_sprint_pack"] is expected

    first = (await client.post(f"{path}/generate")).json()["data"]
    assert "job_revision" not in first["content"]
    await availability(True)
    job_path = f"/api/v1/jobs/{application.job_id}"
    assert (await client.patch(job_path, json={"city": "杭州"})).status_code == 200
    await availability(True)
    requirements = [
        {
            "text": "熟悉 Redis 持久化",
            "skill_tag": "Redis 持久化",
            "must_have": True,
            "type": "skill",
        }
    ]
    updated = await client.patch(job_path, json={"parsed_requirements": requirements})
    assert updated.status_code == 200
    await availability(False)
    second = (await client.post(f"{path}/generate")).json()["data"]
    assert first["id"] == second["id"]
    assert any(q["topic_key"] == "redis.persistence" for q in second["content"]["top_questions"])
    await availability(True)
    stored = await db_session.scalar(select(SprintPack))
    assert "job_revision" in stored.content_json
    stored.content_json = {k: v for k, v in stored.content_json.items() if k != "job_revision"}
    await db_session.commit()
    await availability(False)
    await client.post(f"{path}/generate")
    await availability(True)
    assert (
        await client.patch(job_path, json={"company": "新公司", "title": "新职位"})
    ).status_code == 200
    await availability(False)
    regenerated = (await client.post(f"{path}/generate")).json()["data"]
    assert regenerated["content"]["company"] == "新公司"
    assert regenerated["content"]["job_title"] == "新职位"
    await availability(True)


async def test_job_change_during_generation_cannot_replace_newer_sprint_pack(
    test_engine, monkeypatch
):
    factory = async_sessionmaker(test_engine, expire_on_commit=False)
    async with factory.begin() as db:
        user = User(email="job-race@example.org", name="测试", password_hash="unused")
        db.add(user)
        await db.flush()
        application, _ = await _application_with_draft(db, user)
    ids = {"application_id": application.id, "user_id": user.id}
    original = sprint.generate_questions
    changed = False

    async def change_job(slots):
        nonlocal changed
        if not changed:
            changed = True
            async with factory.begin() as other:
                await other.execute(
                    update(JobDescription)
                    .where(JobDescription.id == application.job_id)
                    .values(title="新职位")
                )
            async with factory.begin() as other:
                await sprint.generate_sprint_pack(other, **ids)
        return await original(slots)

    monkeypatch.setattr(sprint, "generate_questions", change_job)
    async with factory() as db:
        with pytest.raises(APIError) as failure:
            await sprint.generate_sprint_pack(db, **ids)
        assert failure.value.status_code == 409
        stored = await db.scalar(select(SprintPack))
        assert stored.content_json["job_title"] == "新职位"


async def test_sprint_does_not_trust_a_revision_from_another_account(client, db_session, api_user):
    application, _ = await _application_with_draft(db_session, api_user)
    other = User(email="other@example.org", name="其他账号", password_hash="unused")
    db_session.add(other)
    await db_session.flush()
    foreign, _ = await _application_with_draft(db_session, other)
    application.resume_id = foreign.resume_id
    application.resume_revision_id = foreign.resume_revision_id
    await db_session.commit()

    path = f"/api/v1/sprint/{application.id}"
    generated = (await client.post(f"{path}/generate")).json()["data"]
    assert generated["content"]["resume_metrics"] == []
    assert generated["content"]["resume_revision_id"] is None
    assert generated["content"]["resume_version"] is None
    assert (await client.get(path)).json()["data"] == generated
    cached = await db_session.scalar(select(SprintPack))
    cached.content_json = {
        **cached.content_json,
        "resume_revision_id": str(foreign.resume_revision_id),
        "resume_version": 1,
        "resume_metrics": ["31%"],
    }
    await db_session.commit()
    assert (await client.get(path)).status_code == 404


async def test_sprint_rebind_during_generation_cannot_publish_stale_pack(test_engine, monkeypatch):
    factory = async_sessionmaker(test_engine, expire_on_commit=False)
    async with factory.begin() as db:
        user = User(email="race@example.org", name="测试", password_hash="unused")
        db.add(user)
        await db.flush()
        application, draft = await _application_with_draft(db, user)
    ids = {"application_id": application.id, "user_id": user.id}
    generate = sprint.generate_questions

    async def rebind(slots):
        async with factory.begin() as other:
            await other.execute(
                update(Application)
                .where(Application.id == application.id)
                .values(resume_revision_id=draft.id)
            )
        return await generate(slots)

    monkeypatch.setattr(sprint, "generate_questions", rebind)
    async with factory() as db:
        with pytest.raises(APIError) as failure:
            await sprint.generate_sprint_pack(db, **ids)
        assert failure.value.status_code == 409
        assert await db.scalar(select(SprintPack.id)) is None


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
