import json

from sqlalchemy import select

from app.api.v1.jobs import get_jobs_llm
from app.main import app
from app.models import JobDescription, MemorySource
from app.providers.llm import MockLLMProvider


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
