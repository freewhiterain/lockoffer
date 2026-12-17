"""Follow one candidate end to end through the HTTP API, including real memory jobs."""

import json
from datetime import UTC, datetime, timedelta
from functools import partial

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.jobs import execute_async_job
from app.main import app
from app.services import memory_recalculation

TOPIC = "redis.persistence"
SESSIONS = "/interviews/sessions"
QUEUE = "/memory/review-queue"


@pytest.fixture
async def candidate(test_engine, monkeypatch):
    # A worker on its own connection must see the HTTP transaction's committed state.
    factory = async_sessionmaker(test_engine, expire_on_commit=False)

    async def request_session():
        async with factory() as session:
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_db_session, request_session)
    worker = partial(execute_async_job, session_factory=factory)
    monkeypatch.setattr(memory_recalculation, "execute_async_job", worker)
    monkeypatch.setattr(get_settings(), "llm_provider", "mock")
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test/api/v1") as client:
        credentials = {"email": "candidate@example.com", "password": "test-only-password"}
        registered = await client.post(
            "/auth/register", json={**credentials, "name": "林秋", "target_role": "后端工程师"}
        )
        client.headers["Authorization"] = "Bearer " + _data(registered, 201)["access_token"]
        yield client


def _data(response: Response, status: int = 200):
    assert response.status_code == status, response.text
    assert response.json()["code"] == 0
    return response.json()["data"]


async def _apply(client):
    resume = "# 林秋\n## 项目经历\n### 订单服务 | 后端开发\n- 维护订单缓存。"
    uploaded = await client.post(
        "/resumes/import", files={"file": ("resume.md", resume.encode(), "text/markdown")}
    )
    imported = _data(uploaded, 201)
    content = imported["content_json"]
    [project] = content["projects"]
    assert project["name"] == "订单服务"
    project["bullets"][0]["text"] = "为订单缓存配置 Redis 持久化并参与恢复演练。"
    path = f"/resumes/{imported['id']}"
    edit = {"content_json": content, "expected_version": imported["version"]}
    saved = _data(await client.patch(path, json=edit))
    assert saved["version"] == imported["version"] + 1
    assert _data(await client.get(path))["content_json"] == content

    jd = "公司：云帆科技\n岗位：后端工程师\n任职要求：熟悉 Redis 持久化与故障恢复。"
    job = _data(await client.post("/jobs/parse", json={"raw_text": jd}), 201)
    [requirement] = job["parsed_requirements"]
    assert requirement["skill_tag"] == TOPIC
    body = {"job_id": job["id"], "resume_id": saved["id"], "stage": "interview_1"}
    card = _data(await client.post("/applications", json=body), 201)
    start = datetime.now(UTC) + timedelta(hours=36)
    schedule = {
        "title": "技术一面",
        "event_type": "interview",
        "application_id": card["id"],
        "start_at": start.isoformat(),
        "end_at": (start + timedelta(hours=1)).isoformat(),
    }
    event = _data(await client.post("/schedules", json=schedule), 201)
    assert event["company"] == job["company"]
    return card


async def _completed_job(client, job_id):
    # ASGITransport waits for FastAPI's response background tasks before returning.
    job = _data(await client.get(f"/jobs/{job_id}"))
    assert (job["job_type"], job["status"], job["progress"]) == (
        "memory_recompute",
        "completed",
        100,
    )
    return job["result"]


async def _practice(client, card, body, answers):
    started = _data(await client.post(SESSIONS, json=body), 201)
    session = started["session"]
    assert session["application_id"] == card["id"]
    assert session["resume_id"] == card["resume_id"]
    assert session["days_until_interview"] == 1
    [turn] = started["turns"]
    assert turn["topic_key"] == TOPIC
    path = f"{SESSIONS}/{session['id']}"
    for index, answer in enumerate(answers):
        response = await client.post(
            f"{path}/turns/{turn['id']}/answer", json={"answer_text": answer}
        )
        assert response.status_code == 200, response.text
        assert response.headers["content-type"].startswith("text/event-stream")
        event, done = response.text.strip().split("\n\n")
        final = index == len(answers) - 1
        assert event.startswith("event: turn_complete\n" if final else "event: followup\n")
        assert done.startswith("event: done\n")
        assert json.loads(done.split("data: ")[1])["session_complete"] is final

    completed = _data(await client.post(f"{path}/finish"))
    result = await _completed_job(client, completed["memory_job_id"])
    report = _data(await client.get(f"{path}/report"))
    assert report["session"]["job_id"] == card["job_id"]
    assert report["report"]["answered_count"] == 1
    [detail] = report["report"]["turns"]
    assert detail["answer_text"].splitlines() == answers
    return report["report"], result


@pytest.mark.parametrize(
    ("resource", "key"), [("jobs", "job_id"), ("applications", "id"), ("resumes", "resume_id")]
)
async def test_reports_and_conversations_survive_context_removal(candidate, resource, key):
    card = await _apply(candidate)
    focus = {"application_id": card["id"], "total_questions": 1, "focus_topic_keys": [TOPIC]}
    answers = ["选择持久化。", "用快照。", "恢复数据。"]
    report, _ = await _practice(candidate, card, focus, answers)
    [session] = _data(await candidate.get(SESSIONS))["items"]
    thread = _data(
        await candidate.post("/chat/threads", json={"context_application_id": card["id"]}), 201
    )["thread"]
    assert _data(await candidate.delete(f"/{resource}/{card[key]}"))["deleted"]

    saved = _data(await candidate.get(f"{SESSIONS}/{session['id']}/report"))
    assert saved["report"] == report
    current = saved["session"]
    assert current["job_id"] == (None if resource == "jobs" else card["job_id"])
    assert current["resume_id"] == (None if resource == "resumes" else card["resume_id"])
    expected_application = card["id"] if resource == "resumes" else None
    assert current["application_id"] == expected_application
    [saved_thread] = _data(await candidate.get("/chat/threads"))
    assert saved_thread["id"] == thread["id"]
    assert saved_thread["context_application_id"] == expected_application


async def test_resume_to_interview_and_personalized_reassessment(candidate):
    card = await _apply(candidate)
    # Job requirements and resume claims alone are not direct interview evidence.
    assert _data(await candidate.get(QUEUE))["total"] == 0
    focus = {"application_id": card["id"], "total_questions": 1, "focus_topic_keys": [TOPIC]}
    weak = ["只知道会写入磁盘。", "我只看过配置。", "恢复流程不太清楚。"]
    first, result = await _practice(candidate, card, focus, weak)
    assert first["overall_score"] < 75
    [mistake] = _data(await candidate.get("/interviews/mistakes"))["items"]
    assert mistake["topic_key"] == TOPIC
    assert mistake["initial_score"] == first["overall_score"]
    [item] = _data(await candidate.get(QUEUE))["items"]
    assert item["topic_key"] == TOPIC
    assert item["status"] == "unassessed"
    assert item["direct_evidence_weight_180d"] > 0
    assert datetime.fromisoformat(item["review_at"]) < datetime.fromisoformat(item["interview_at"])

    rebuild = _data(await candidate.post("/memory/recompute"), 202)
    assert await _completed_job(candidate, rebuild["job_id"]) == result
    [review] = _data(await candidate.get(QUEUE))["items"]
    assert review["direct_evidence_weight_180d"] == item["direct_evidence_weight_180d"]
    better = (
        "我负责订单缓存恢复演练。因为快照之间可能丢写，所以方案采用 RDB 快照配合 AOF 每秒刷盘。"
        "例如停止写入后重启实例，核对恢复结果与订单流水的差异，并记录关键指标和恢复耗时。"
    )
    second, _ = await _practice(candidate, card, review["practice"], [better])
    assert second["previous_score"] == first["overall_score"]
    assert second["overall_score"] > first["overall_score"]
    [updated] = _data(await candidate.get(QUEUE))["items"]
    assert updated["direct_evidence_weight_180d"] > item["direct_evidence_weight_180d"]
