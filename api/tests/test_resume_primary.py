import asyncio

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.database import get_db_session
from app.core.security import create_token
from app.main import app
from app.models import AsyncJob, User

PATH = "/api/v1/resumes"
SOURCES = "/api/v1/memory/sources"


async def _claims(client):
    rows = (await client.get(SOURCES)).json()["data"]
    return [r for r in rows if r["source_type"] == "resume_claim" and not r["is_superseded"]]


async def _create(client, title, content):
    response = await client.post(PATH, json={"title": title, "content_json": content})
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def _selected(client):
    response = await client.get(PATH)
    return [doc["id"] for doc in response.json()["data"] if doc["is_primary"]]


async def _summary(client):
    response = await client.get("/api/v1/dashboard/overview")
    return response.json()["data"]["quick_cards"]["resumes"]["summary"]


@pytest.mark.parametrize(
    "section,entry,text",
    [
        ("education", {"school": "示例大学"}, "示例大学"),
        ("education", {"degree": "计算机科学硕士"}, "计算机科学硕士"),
        ("education", {"highlights": ["分布式系统"]}, "分布式系统"),
        ("awards", {"title": "程序设计赛", "detail": "一等奖"}, "程序设计赛 一等奖"),
    ],
)
async def test_education_or_award_alone_is_a_claim(client, api_user, section, entry, text):
    doc = await _create(client, "学习经历", {section: [{"id": "a", **entry}]})
    assert doc["is_primary"]
    [source] = await _claims(client)
    assert source["ref_id"] == doc["id"] and source["version"] == 1
    assert source["content_preview"] == text


async def test_empty_template_waits_for_content_and_cannot_displace_another(client, api_user):
    template = {
        "basics": {"name": "甲", "phone": "13800000000"},
        "skills": [{"id": "a", "category": "专业技能"}],
        "projects": [{"id": "p", "tech_stack": [" "]}],
    }
    empty = await _create(client, "空白", template)
    assert not empty["is_primary"]
    assert not await _claims(client)
    assert "未设置主简历" in await _summary(client)
    path = f"{PATH}/{empty['id']}"
    assert (await client.put(f"{path}/primary")).status_code == 422
    update = {"content_json": {"skills": [{"id": "a", "items": "Redis 持久化"}]}}
    saved = await client.patch(path, json=update)
    assert saved.json()["data"]["is_primary"]
    assert "主简历 空白" in await _summary(client)
    other = await _create(client, "其它", {"education": [{"id": "e", "school": "大学"}]})
    assert not other["is_primary"]
    cleared = await client.patch(path, json={"expected_version": 2, "content_json": {}})
    assert not cleared.json()["data"]["is_primary"]
    assert await _selected(client) == [other["id"]]
    [remaining] = await _claims(client)
    assert remaining["ref_id"] == other["id"]
    assert (await client.put(f"{path}/primary")).status_code == 422
    assert await _selected(client) == [other["id"]]
    assert (await client.delete(f"{PATH}/{other['id']}")).status_code == 200
    assert await _selected(client) == []


async def test_resubmitting_unchanged_content_preserves_source(client, api_user, db_session):
    doc = await _create(client, "初版", {"basics": {"headline": "后端"}})
    [original] = await _claims(client)
    path = f"{PATH}/{doc['id']}"
    changes = {"title": "新标题", "content_json": doc["content_json"], "expected_version": 1}
    updated = await client.patch(path, json=changes)
    assert updated.status_code == 200
    assert updated.json()["data"]["version"] == 2
    assert (await client.get(SOURCES)).json()["data"] == [original]
    jobs = select(AsyncJob.id).where(AsyncJob.job_type == "memory_recompute")
    assert len((await db_session.scalars(jobs)).all()) == 1


async def test_switch_primary_is_private_idempotent_and_preserves_history(
    client, api_user, db_session
):
    first = await _create(client, "初版", {"basics": {"headline": "后端"}})
    second = await _create(client, "定制", {"projects": [{"id": "p", "name": "库存"}]})
    assert first["is_primary"] and not second["is_primary"]
    target = f"{PATH}/{second['id']}"
    jobs = select(AsyncJob.id).where(AsyncJob.job_type == "memory_recompute")
    previous = set(await db_session.scalars(jobs))
    for _ in range(2):
        chosen = await client.put(f"{target}/primary")
        assert chosen.status_code == 200
        data = chosen.json()["data"]
        assert data["is_primary"] and data["id"] == second["id"] and data["version"] == 1
    assert len(set(await db_session.scalars(jobs)) - previous) == 1
    assert len((await client.get(f"{target}/revisions")).json()["data"]) == 1
    assert await _selected(client) == [second["id"]]
    assert "主简历 定制" in await _summary(client)

    stranger = User(name="其他人", email="other@example.org", password_hash="unused")
    db_session.add(stranger)
    await db_session.commit()
    headers = {"Authorization": "Bearer " + create_token(str(stranger.id), token_type="access")}
    response = await client.put(f"{PATH}/{first['id']}/primary", headers=headers)
    assert response.status_code == 404
    assert await _selected(client) == [second["id"]]
    assert (await client.delete(target)).status_code == 200
    assert await _selected(client) == [first["id"]]


@pytest.mark.parametrize("tailored", [False, True])
async def test_import_can_be_first_primary_and_copy_does_not_replace_it(client, api_user, tailored):
    content = "# 林秋\n## 项目经历\n### 订单服务 | 后端开发\n- 维护订单缓存。"
    response = await client.post(
        f"{PATH}/import", files={"file": ("resume.md", content.encode(), "text/markdown")}
    )
    assert response.status_code == 201
    doc = response.json()["data"]
    assert doc["is_primary"]
    [source] = await _claims(client)
    assert source["ref_id"] == doc["id"] and source["version"] == 1
    assert "维护订单缓存" in source["content_preview"]
    assert "林秋" not in source["content_preview"]
    path = f"{PATH}/{doc['id']}"
    if tailored:
        jd = "公司：云帆科技\n岗位：后端工程师\n任职要求：熟悉 Redis 持久化与故障恢复。"
        job = await client.post("/api/v1/jobs/parse", json={"raw_text": jd})
        body = {"job_id": job.json()["data"]["id"]}
        copy = await client.post(f"{path}/create-tailored-copy", json=body)
    else:
        copy = await client.post(f"{path}/duplicate")
    assert copy.status_code == 201, copy.text
    clone = copy.json()["data"]["resume"] if tailored else copy.json()["data"]
    assert not clone["is_primary"]
    assert await _selected(client) == [doc["id"]]
    assert (await client.delete(path)).status_code == 200
    [copy_claim] = await _claims(client)
    assert copy_claim["ref_id"] == clone["id"] and copy_claim["version"] == 1
    assert copy_claim["id"] != source["id"]
    assert copy_claim["content_preview"] == source["content_preview"]


async def test_concurrent_creation_and_switch_leave_one_primary(
    test_engine, monkeypatch: pytest.MonkeyPatch
):
    factory = async_sessionmaker(test_engine, expire_on_commit=False)

    async def connection():
        async with factory() as db:
            yield db

    async def defer(job_id):
        pass

    monkeypatch.setitem(app.dependency_overrides, get_db_session, connection)
    monkeypatch.setattr("app.services.memory_recalculation.execute_async_job", defer)
    async with factory() as db:
        user = User(name="并行", email="two@example.org", password_hash="unused")
        db.add(user)
        await db.commit()
    token = create_token(str(user.id), token_type="access")
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        client.headers["Authorization"] = f"Bearer {token}"
        docs = await asyncio.gather(
            *(
                _create(client, title, {"basics": {"headline": title}})
                for title in ("前端", "后端", "算法")
            )
        )
        assert sum(doc["is_primary"] for doc in docs) == 1
        remaining = [doc["id"] for doc in docs if not doc["is_primary"]]
        requests = [client.put(f"{PATH}/{key}/primary") for key in remaining]
        assert all(response.status_code == 200 for response in await asyncio.gather(*requests))
        [selected] = await _selected(client)
        assert selected in remaining


async def test_removed_claim_stays_removed_on_copy_rebinding_and_switch(client, api_user):
    body = {
        "basics": {"name": "不写入记忆", "email": "private@example.com", "phone": "13800000000"},
        "skills": [{"id": "s", "items": "Redis 持久化"}],
    }
    doc = await _create(client, "已清理", body)
    [source] = await _claims(client)
    assert "Redis 持久化" in source["content_preview"]
    assert "不写入记忆" not in source["content_preview"]
    assert "private@example.com" not in source["content_preview"]
    assert "13800000000" not in source["content_preview"]
    removed = await client.delete(f"{SOURCES}/{source['id']}")
    assert removed.status_code == 200

    path = f"{PATH}/{doc['id']}"
    jd = "公司：云帆科技\n岗位：后端工程师\n任职要求：熟悉 Redis 持久化与故障恢复。"
    job = await client.post("/api/v1/jobs/parse", json={"raw_text": jd})
    job_id = job.json()["data"]["id"]
    copy = await client.post(f"{path}/duplicate")
    assert copy.status_code == 201
    tailored = await client.post(f"{path}/create-tailored-copy", json={"job_id": job_id})
    assert tailored.status_code == 201, tailored.text
    other_path = f"{PATH}/{tailored.json()['data']['resume']['id']}"
    assert (await client.put(f"{other_path}/primary")).status_code == 200
    assert (await client.put(f"{path}/primary")).status_code == 200
    body["basics"]["name"] = "更新姓名"
    changes = {"title": "新标题", "content_json": body, "target_job_id": job_id}
    assert (await client.patch(path, json=changes)).status_code == 200
    assert await _claims(client) == []

    body["skills"][0]["items"] = "MySQL 索引"
    edit = {"expected_version": 2, "content_json": body}
    assert (await client.patch(path, json=edit)).status_code == 200
    [new] = await _claims(client)
    assert new["version"] == 3 and "MySQL 索引" in new["content_preview"]
    assert "Redis" not in new["content_preview"]
