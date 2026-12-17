from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1 import resumes, reviews
from app.main import app
from app.models import Application, AsyncJob, InterviewSession, JobDescription, MemorySource, Resume
from app.providers.storage import LocalStorageProvider

RESUMES = "/api/v1/resumes"
UPLOAD = "/api/v1/reviews/upload-audio"
AUDIO = {"file": ("answer.mp3", b"ID3 speech sample", "audio/mpeg")}


@pytest.fixture(autouse=True)
async def owner(client: AsyncClient) -> UUID:
    response = await client.post(
        "/api/v1/auth/register",
        json={"name": "复盘", "email": "review@example.com", "password": "ValidPass123"},
    )
    assert response.status_code == 201
    data = response.json()["data"]
    client.headers["Authorization"] = f"Bearer {data['access_token']}"
    return UUID(data["user"]["id"])


@pytest.fixture
def recording(monkeypatch, tmp_path):
    storage = LocalStorageProvider(tmp_path)
    dispatch = AsyncMock()
    monkeypatch.setitem(app.dependency_overrides, reviews.get_review_storage, lambda: storage)
    monkeypatch.setitem(app.dependency_overrides, reviews.get_review_job_executor, lambda: dispatch)
    return storage, dispatch


def _error(response: Response, status: int, code: int) -> dict:
    assert response.status_code == status, response.text
    body = response.json()
    assert body["code"] == code
    assert body["request_id"] and body["message"]
    return body


async def _no_recording(db: AsyncSession, dispatch: AsyncMock, tmp_path) -> None:
    dispatch.assert_not_awaited()
    assert not list(tmp_path.rglob("*.mp3"))
    assert await db.scalar(select(InterviewSession.id).limit(1)) is None
    assert await db.scalar(select(AsyncJob.id).limit(1)) is None


@pytest.mark.parametrize("field", ["application_id", "job_id", "resume_id"])
async def test_explicit_missing_binding_has_no_side_effects(
    client, db_session, recording, tmp_path, field
):
    response = await client.post(UPLOAD, files=AUDIO, data={field: str(uuid4())})
    _error(response, 404, 40401)
    await _no_recording(db_session, recording[1], tmp_path)


async def test_conflicting_links_rejected_before_upload_and_defaults_still_work(
    client, owner, db_session, recording, tmp_path
):
    jobs = [
        JobDescription(
            user_id=owner,
            company=name,
            title="研发",
            role_category="backend",
            raw_text="后端",
            parsed_requirements=[],
        )
        for name in ("甲", "乙")
    ]
    docs = [
        Resume(
            user_id=owner, title=name, template_id="atelier-clean", content_json={}, style_config={}
        )
        for name in ("主简历", "备用")
    ]
    db_session.add_all([*jobs, *docs])
    await db_session.flush()
    application = Application(
        user_id=owner, job_id=jobs[0].id, resume_id=docs[0].id, stage="interview_1"
    )
    db_session.add(application)
    await db_session.commit()
    form = {"application_id": str(application.id)}
    for field, other in (("job_id", jobs[1]), ("resume_id", docs[1])):
        response = await client.post(UPLOAD, files=AUDIO, data={**form, field: str(other.id)})
        _error(response, 404, 40401)
    await _no_recording(db_session, recording[1], tmp_path)

    accepted = await client.post(UPLOAD, files=AUDIO, data=form)
    assert accepted.status_code == 201
    data = accepted.json()["data"]
    session = await db_session.get(InterviewSession, UUID(data["session_id"]))
    assert (session.job_id, session.resume_id) == (jobs[0].id, docs[0].id)
    recording[1].assert_awaited_once_with(UUID(data["job_id"]))


@pytest.mark.parametrize("failure", ["storage", "commit"])
async def test_upload_compensates_partial_failures(
    client, db_session, recording, monkeypatch, tmp_path, failure
):
    storage, dispatch = recording
    put = storage.put

    async def interrupted_write(key, content, content_type):
        await put(key, content, content_type)
        raise OSError("storage interrupted")

    async def failed_commit():
        await db_session.flush()
        raise RuntimeError("transaction failed")

    if failure == "storage":
        monkeypatch.setattr(storage, "put", interrupted_write)
    else:
        monkeypatch.setattr(db_session, "commit", failed_commit)
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url=client.base_url,
        headers=client.headers,
    ) as transport_client:
        response = await transport_client.post(UPLOAD, files=AUDIO)
    await _no_recording(db_session, dispatch, tmp_path)
    if failure == "storage":
        _error(response, 503, 50301)
    else:
        _error(response, 500, 50001)


async def test_committed_recording_survives_readback_failure(
    client, db_session, recording, monkeypatch
):
    storage, dispatch = recording
    monkeypatch.setattr(db_session, "refresh", AsyncMock(side_effect=TimeoutError("readback")))
    response = await client.post(UPLOAD, files=AUDIO)
    assert response.status_code == 201
    data = response.json()["data"]
    job = await db_session.get(AsyncJob, UUID(data["job_id"]))
    assert job.payload["session_id"] == data["session_id"]
    assert await storage.get(job.payload["storage_key"]) == AUDIO["file"][1]
    dispatch.assert_awaited_once_with(job.id)


async def test_rejected_resume_changes_preserve_the_latest_snapshot(client, db_session):
    missing = str(uuid4())
    rejected = await client.post(RESUMES, json={"target_job_id": missing})
    _error(rejected, 404, 40401)
    assert await db_session.scalar(select(Resume.id)) is None

    created = await client.post(RESUMES, json={"title": "初稿"})
    path = f"{RESUMES}/{created.json()['data']['id']}"
    saved = await client.patch(path, json={"title": "定稿"})
    assert saved.status_code == 200 and saved.json()["data"]["version"] == 2
    invalid = {"target_job_id": missing, "title": "未保存"}
    stale = await client.patch(path, json={**invalid, "expected_version": 1})
    assert _error(stale, 409, 40902)["data"] == {"current_version": 2, "expected_version": 1}
    patch = await client.patch(path, json={**invalid, "expected_version": 2})
    _error(patch, 404, 40401)
    invalid_title = await client.patch(path, json={"title": None, "expected_version": 2})
    _error(invalid_title, 400, 40001)
    restore = await client.post(f"{path}/revisions/{missing}/restore", json={"expected_version": 2})
    _error(restore, 404, 40401)
    latest = (await client.get(path)).json()["data"]
    assert (latest["title"], latest["version"], latest["target_job_id"]) == ("定稿", 2, None)
    history = (await client.get(f"{path}/revisions")).json()["data"]
    assert [item["version"] for item in history] == [2, 1]
    assert await db_session.scalar(select(MemorySource.id)) is None
    assert await db_session.scalar(select(AsyncJob.id)) is None


async def test_invalid_pdf_output_is_not_served_as_a_download(client, monkeypatch):
    created = await client.post(RESUMES, json={})
    monkeypatch.setattr(resumes, "render_resume_pdf", AsyncMock(return_value=(b"not PDF", 1)))
    response = await client.post(f"{RESUMES}/{created.json()['data']['id']}/export-pdf")
    _error(response, 500, 50001)
    assert "content-disposition" not in response.headers
