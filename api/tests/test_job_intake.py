import json

from sqlalchemy import select

from app.api.v1.jobs import get_jobs_llm
from app.main import app
from app.models import Application, JobDescription, MemorySource
from app.providers.llm import MockLLMProvider
from app.seeds.demo_seed import _seed_jobs
from app.services.interview_engine.sessions import _job_candidates
from app.services.memory_engine.taxonomy import TAXONOMY


async def account(client, key):
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": f"{key}@example.org", "password": "PracticeLong123", "name": key},
    )
    return {"Authorization": "Bearer " + response.json()["data"]["access_token"]}


async def test_offline_intake_and_reparse_propose_changes_without_overwriting(client, db_session):
    headers = await account(client, "offline")
    text = (
        "公司：青松科技\n职位：前端工程师\n工作地点：杭州\n用工类型：全职\n"
        "任职要求：熟悉 React 并发渲染和前端性能优化。"
    )
    created = await client.post("/api/v1/jobs/parse", headers=headers, json={"raw_text": text})
    assert created.status_code == 201
    item = created.json()["data"]
    assert item["company"] == "青松科技"
    assert item["title"] == "前端工程师" and item["role_category"] == "frontend"
    assert item["city"] == "杭州" and item["employment_type"] == "full_time"
    assert item["parse_method"] == "rules"
    assert item["parsed_requirements"][0]["text"] in text
    path = "/api/v1/jobs/" + item["id"]
    result = await client.patch(path, headers=headers, json={"title": "前端研发（手动修正）"})
    assert result.status_code == 200
    other = await account(client, "other")
    assert (await client.post(path + "/reparse", headers=other)).status_code == 404
    response = await client.post(path + "/reparse", headers=headers)
    assert response.status_code == 200
    assert response.json()["data"]["proposed_changes"]["title"] == "前端工程师"
    assert (await client.get(path, headers=headers)).json()["data"][
        "title"
    ] == "前端研发（手动修正）"
    assert len((await db_session.scalars(select(MemorySource))).all()) == 1


async def test_failed_parse_has_manual_path_and_duplicate_save_is_safe(client, db_session):
    headers = await account(client, "manual")
    text = "我们正在招聘，需要独立设计和维护数据分析平台，负责报表和数据质量校验，熟悉 SQL。"
    provider = MockLLMProvider(["bad"] * 4)
    app.dependency_overrides[get_jobs_llm] = lambda: provider
    try:
        response = await client.post("/api/v1/jobs/parse", headers=headers, json={"raw_text": text})
    finally:
        app.dependency_overrides.pop(get_jobs_llm, None)
    assert response.status_code == 422
    assert response.json()["data"]["reason"] == "invalid_model_output"
    assert response.json()["data"]["raw_text"] == text
    assert await db_session.scalar(select(JobDescription)) is None
    body = {"raw_text": text, "title": "数据分析师", "company": "青松科技"}
    response = await client.post("/api/v1/jobs", headers=headers, json=body)
    assert response.status_code == 201
    item = response.json()["data"]
    assert item["role_category"] == "data" and item["employment_type"] == "unspecified"
    duplicate = await client.post("/api/v1/jobs", headers=headers, json=body)
    assert duplicate.status_code == 200 and duplicate.json()["data"]["id"] == item["id"]
    conflict = await client.post(
        "/api/v1/jobs", headers=headers, json={**body, "company": "另一家公司"}
    )
    assert conflict.status_code == 409 and conflict.json()["data"]["job_id"] == item["id"]
    assert len((await db_session.scalars(select(MemorySource))).all()) == 1
    cached = await client.post("/api/v1/jobs/parse", headers=headers, json={"raw_text": text})
    assert cached.json()["data"]["cached"] is True
    assert cached.json()["data"]["title"] == body["title"]

    candidate = {
        "company": "青松科技",
        "title": "数据分析师",
        "role_category": "data",
        "employment_type": "full_time",
        "parsed_requirements": [],
    }
    provider = MockLLMProvider([json.dumps(candidate)])
    app.dependency_overrides[get_jobs_llm] = lambda: provider
    try:
        result = await client.post("/api/v1/jobs/" + item["id"] + "/reparse", headers=headers)
        assert result.json()["data"]["proposed_changes"] == {"employment_type": "full_time"}
    finally:
        app.dependency_overrides.pop(get_jobs_llm, None)


async def test_unlabeled_job_text_requires_confirmation_in_offline_mode(client, db_session):
    headers = await account(client, "unknown")
    text = "团队希望你能配合其他部门推进重点项目验收，并在项目结束后持续开展监测回访。"
    result = await client.post("/api/v1/jobs/parse", headers=headers, json={"raw_text": text})
    assert result.status_code == 422
    assert result.json()["data"]["reason"] == "missing_fields"
    assert result.json()["data"]["missing_fields"] == ["company", "title"]
    assert await db_session.scalar(select(JobDescription)) is None


async def test_seed_requirements_are_editable_without_rewriting_stored_topics(
    client, db_session, api_user
):
    await _seed_jobs(db_session, api_user.id)
    await db_session.commit()
    jobs = (await db_session.scalars(select(JobDescription))).all()
    original = {str(job.id): [dict(row) for row in job.parsed_requirements] for job in jobs}
    listing = (await client.get("/api/v1/jobs")).json()["data"]
    assert listing["total"] == 3
    for item in listing["items"]:
        path = "/api/v1/jobs/" + item["id"]
        rows = item["parsed_requirements"]
        assert len(rows) == 3
        topics = [row["topic_key"] for row in original[item["id"]]]
        assert [row["text"] for row in rows] == [TAXONOMY[key].topic_label for key in topics]
        assert [row["skill_tag"] for row in rows] == topics
        assert all(row["type"] == "skill" and row["must_have"] is False for row in rows)
        detail = await client.get(path)
        assert detail.json()["data"]["parsed_requirements"] == rows
    assert not db_session.dirty
    for job in jobs:
        await db_session.refresh(job)
        assert job.parsed_requirements == original[str(job.id)]

    # The editor can submit the response directly to the strict PATCH schema.
    item = listing["items"][0]
    path = "/api/v1/jobs/" + item["id"]
    rows = item["parsed_requirements"]
    rows[0]["text"] = "优先考虑相关项目经验"
    patched = await client.patch(path, json={"parsed_requirements": rows})
    assert patched.status_code == 200
    assert patched.json()["data"]["parsed_requirements"] == rows
    updated = next(job for job in jobs if str(job.id) == item["id"])
    await db_session.refresh(updated)
    assert [c["topic_key"] for c in _job_candidates(updated)] == [
        row["topic_key"] for row in original[item["id"]]
    ]


async def test_job_projection_preserves_real_fields_and_maps_legacy_stage(
    client, db_session, api_user
):
    explicit = {"text": "有验收经验", "skill_tag": "QA", "type": "experience", "must_have": True}
    stored = [
        explicit,
        {"topic_key": "custom.tool", "weight": 1.0, "must_have": False},
        {"text": "理解消息重试", "topic_key": "kafka.idempotency", "must_have": True},
        {"text": "   "},
        None,
    ]
    job = JobDescription(
        user_id=api_user.id,
        raw_text="岗位说明",
        title="工程师",
        company="一帆",
        role_category="backend",
        parsed_requirements=stored,
    )
    db_session.add(job)
    await db_session.flush()
    application = Application(user_id=api_user.id, job_id=job.id, stage="resume_screen")
    db_session.add(application)
    await db_session.commit()
    path = f"/api/v1/jobs/{job.id}"
    response = await client.get(path)
    assert response.status_code == 200
    detail = response.json()["data"]
    rows = detail["parsed_requirements"]
    assert len(rows) == 3
    assert rows[0] == explicit
    assert rows[1]["text"] and rows[1]["skill_tag"] == "custom.tool"
    assert rows[1]["must_have"] is False
    assert rows[2] == {
        "text": "理解消息重试",
        "skill_tag": "kafka.idempotency",
        "must_have": True,
        "type": "skill",
    }
    assert detail["applications"][0]["stage"] == "screening"
    await db_session.refresh(application)
    assert application.stage == "resume_screen"
    await db_session.refresh(job)
    assert job.parsed_requirements == stored


async def test_job_filters_use_practice_directions_before_pagination(client, db_session, api_user):
    rows = [
        ("后端开发", "研发", "backend"),
        (" BACK-End ", "研发", "backend"),
        ("unspecified", "Python工程师", "backend"),
        ("产品经理", "Java 后端研发", "pm"),
        ("私有方向", "AI 产品经理", "pm"),
        ("自定义", "硬件工程师", None),
        ("前端研发", "Python工程师", "frontend"),
    ]
    for i, (label, title, _) in enumerate(rows):
        db_session.add(
            JobDescription(
                user_id=api_user.id,
                company=f"公司{i}",
                role_category=label,
                title=title,
                raw_text=f"招聘{i}",
                parsed_requirements=[],
            )
        )
    await db_session.commit()

    async def listing(role, **extra):
        result = await client.get("/api/v1/jobs", params={"role_category": role, **extra})
        assert result.status_code == 200
        return result.json()["data"]

    for alias in ("backend", "后端研发", "python"):
        first = await listing(alias, page_size=2)
        last = await listing(alias, page_size=2, page=2)
        assert first["total"] == last["total"] == 3
        assert len(last["items"]) == 1
        items = first["items"] + last["items"]
        assert {j["role_category"] for j in items} == {r[0].strip() for r in rows[:3]}
        assert all(j["role_key"] == "backend" for j in items)
    assert (await listing("pm"))["total"] == 2
    assert (await listing("pm", q="Python"))["total"] == 0
    assert (await listing("私有方向"))["total"] == 1
    assert (await listing("自定义"))["items"][0]["role_key"] is None
    assert (await listing("frontend"))["total"] == 1
