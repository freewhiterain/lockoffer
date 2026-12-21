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


async def test_empty_template_waits_for_content_and_cannot_displace_another(client, api_user):
    empty = await _create(client, "空白", {"basics": {"name": "甲"}, "skills": [{"id": "a"}]})
    assert not empty["is_primary"]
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
    assert (await client.put(f"{path}/primary")).status_code == 422
    assert await _selected(client) == [other["id"]]
    assert (await client.delete(f"{PATH}/{other['id']}")).status_code == 200
    assert await _selected(client) == []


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


async def test_import_can_be_first_primary_and_copy_does_not_replace_it(client, api_user):
    content = "# 林秋\n## 项目经历\n### 订单服务 | 后端开发\n- 维护订单缓存。"
    response = await client.post(
        f"{PATH}/import", files={"file": ("resume.md", content.encode(), "text/markdown")}
    )
    assert response.status_code == 201
    doc = response.json()["data"]
    assert doc["is_primary"]
    copy = await client.post(f"{PATH}/{doc['id']}/duplicate")
    assert not copy.json()["data"]["is_primary"]
    assert await _selected(client) == [doc["id"]]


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
