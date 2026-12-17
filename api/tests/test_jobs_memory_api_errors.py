"""Check job intake and memory failures against the HTTP and database boundaries."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.v1 import jobs, memory
from app.core.database import get_db_session
from app.core.responses import APIError
from app.core.security import create_token
from app.main import app
from app.models import AsyncJob, JobDescription, MemoryIssue, MemorySource, User

JOBS = "/api/v1/jobs"
SOURCES = "/api/v1/memory/sources"
ISSUES = "/api/v1/memory/issues"
RAW = "公司：青松科技\n职位：后端研发\n负责分布式服务的开发、测试和维护，熟悉数据库和缓存。"


def _error(response, status, code):
    assert response.status_code == status, response.text
    payload = response.json()
    assert payload["code"] == code and payload["message"]
    assert payload["request_id"] == response.headers["X-Request-ID"]
    return payload["data"]


@pytest.fixture
async def owner(client, db_session):
    user = User(email="jobs@example.org", password_hash="unused", name="晓月")
    db_session.add(user)
    await db_session.commit()
    token = create_token(str(user.id), token_type="access")
    client.headers["Authorization"] = f"Bearer {token}"
    return user.id


@pytest.mark.parametrize("params", [{"page": 0}, {"page": 1_000_001}, {"page_size": 101}])
async def test_job_list_rejects_out_of_range_pages(client, owner, params):
    _error(await client.get(JOBS, params=params), 400, 40001)


@pytest.mark.parametrize("failure", ["invalid", "timeout", "short", "long"])
async def test_unusable_job_page_does_not_start_parsing_or_learning(
    client, owner, db_session, monkeypatch, failure
):
    async def fetch(url):
        if failure == "invalid":
            raise ValueError("页面格式无效")
        if failure == "timeout":
            raise TimeoutError("private upstream detail")
        return url, "text/plain", b"X" * (29 if failure == "short" else 40001)

    parse = AsyncMock()
    monkeypatch.setattr(jobs, "fetch_jd_html", fetch)
    monkeypatch.setattr(jobs, "parse_job_text", parse)
    response = await client.post(f"{JOBS}/parse", json={"source_url": "https://jobs.example/1"})
    _error(response, 422, 42201)
    assert "private upstream detail" not in response.text
    parse.assert_not_awaited()
    for model in (JobDescription, MemorySource, AsyncJob):
        assert await db_session.scalar(select(model.id)) is None


async def test_failed_reparse_preserves_manual_edits_and_sources(
    client, owner, db_session, monkeypatch
):
    saved = await client.post(JOBS, json={"raw_text": RAW, "company": "青松", "title": "后端主管"})
    assert saved.status_code == 201
    path = f"{JOBS}/{saved.json()['data']['id']}"
    before = (await client.get(path)).json()["data"]
    source = (await client.get(SOURCES)).json()["data"]
    task = (await db_session.scalars(select(AsyncJob.id))).one()
    model = AsyncMock()
    model.complete_structured.side_effect = TimeoutError("internal diagnostic")
    monkeypatch.setitem(app.dependency_overrides, jobs.get_jobs_llm, lambda: model)
    response = await client.post(f"{path}/reparse")
    assert _error(response, 502, 50201) == {"reason": "provider_unavailable", "raw_text": RAW}
    assert "internal diagnostic" not in response.text
    assert (await client.get(path)).json()["data"] == before
    assert (await client.get(SOURCES)).json()["data"] == source
    assert (await db_session.scalars(select(AsyncJob.id))).one() == task


@pytest.mark.parametrize("invalid_field", ["title", "company"])
async def test_invalid_job_patch_does_not_stage_changes_to_other_fields(
    client, owner, db_session, invalid_field
):
    response = await client.post(JOBS, json={"raw_text": RAW, "company": "青松", "title": "后端"})
    path = f"{JOBS}/{response.json()['data']['id']}"
    snapshot = (await client.get(path)).json()["data"]
    body = {"company": "公司改名", "title": "岗位改名", invalid_field: None}
    _error(await client.patch(path, json=body), 400, 40001)
    assert not db_session.dirty
    assert (await client.get(path)).json()["data"] == snapshot


async def test_invalid_memory_actions_keep_evidence_and_status(client, db_session, owner):
    issue = MemoryIssue(
        user_id=owner,
        issue_key="mysql-index",
        issue_type="knowledge_gap",
        topic_key="mysql.index",
        title="索引",
        evidence_ids=[str(uuid4())],
        severity="medium",
        status="open",
    )
    db_session.add(issue)
    await db_session.commit()
    before = (await client.get(ISSUES)).json()["data"]
    _error(await client.get(ISSUES, params={"status": "unknown"}), 400, 40001)
    for body in ({"status": "resolved"}, {"status": "dismissed", "correction_note": "  "}, {}):
        _error(await client.patch(f"{ISSUES}/{issue.id}", json=body), 400, 40001)
    stale = await client.patch(f"{ISSUES}/{uuid4()}", json={"status": "dismissed"})
    _error(stale, 404, 40401)
    assert (await client.get(ISSUES)).json()["data"] == before
    assert await db_session.scalar(select(AsyncJob.id)) is None


async def test_deleted_memory_source_stays_deleted_after_job_edit(client, owner, db_session):
    saved = await client.post(JOBS, json={"raw_text": RAW, "company": "青松", "title": "后端"})
    path = f"{JOBS}/{saved.json()['data']['id']}"
    (source,) = (await client.get(SOURCES)).json()["data"]
    url = f"{SOURCES}/{source['id']}"
    assert (await client.delete(url)).status_code == 200
    tasks = set(await db_session.scalars(select(AsyncJob.id)))
    _error(await client.delete(url), 404, 40401)
    updated = await client.patch(path, json={"parsed_requirements": [], "city": "杭州"})
    assert updated.status_code == 200 and updated.json()["data"]["city"] == "杭州"
    assert (await client.get(SOURCES)).json()["data"] == []
    assert set(await db_session.scalars(select(AsyncJob.id))) == tasks


async def test_failed_recompute_enqueue_rolls_back_source_delete(client, test_engine, monkeypatch):
    # Use a new database session per request so the readback observes the real rollback.
    sessions = async_sessionmaker(test_engine, expire_on_commit=False)

    async def per_request():
        async with sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_session, per_request)
    registration = await client.post(
        "/api/v1/auth/register",
        json={"email": "rollback@example.org", "password": "SamplePass123", "name": "小雨"},
    )
    client.headers["Authorization"] = f"Bearer {registration.json()['data']['access_token']}"
    saved = await client.post(JOBS, json={"raw_text": RAW, "company": "青松", "title": "后端"})
    assert saved.status_code == 201
    sources = (await client.get(SOURCES)).json()["data"]
    async with sessions() as db:
        task = (await db.scalars(select(AsyncJob.id))).one()

    async def fail_after_enqueue(db, user_id, *, background_tasks):
        await jobs.request_memory_recalculation(db, user_id, background_tasks=background_tasks)
        raise APIError(503, 50301, "任务暂不可用")

    monkeypatch.setattr(memory, "request_memory_recalculation", fail_after_enqueue)
    response = await client.delete(f"{SOURCES}/{sources[0]['id']}")
    _error(response, 503, 50301)
    assert (await client.get(SOURCES)).json()["data"] == sources
    async with sessions() as db:
        assert (await db.scalars(select(AsyncJob.id))).one() == task
