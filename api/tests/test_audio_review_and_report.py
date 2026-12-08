from __future__ import annotations

import sys

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import app
from app.models import Application, AsyncJob, InterviewSession, JobDescription, User


async def _register_audio_user(client: AsyncClient, email: str) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "CorrectHorse123", "name": "Audio Candidate"},
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['data']['access_token']}"}


class FakeAudioStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.deleted: list[str] = []

    async def put(self, key: str, content: bytes, content_type: str = "audio/mpeg") -> str:
        self.objects[key] = content
        return key

    async def get(self, key: str) -> bytes:
        return self.objects[key]

    async def delete(self, key: str) -> None:
        self.deleted.append(key)
        self.objects.pop(key, None)


@pytest.mark.asyncio
async def test_upload_audio_validation(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = await _register_audio_user(client, "audio-validation@example.com")
    await _register_audio_user(client, "audio-validation-other@example.com")
    other = await db_session.scalar(
        select(User).where(User.email == "audio-validation-other@example.com")
    )
    assert other is not None
    foreign_job = JobDescription(
        user_id=other.id,
        company="Other Company",
        title="Backend Engineer",
        role_category="backend",
        employment_type="campus",
        raw_text="Backend role with storage reliability responsibilities.",
        parsed_requirements=[],
    )
    db_session.add(foreign_job)
    await db_session.flush()
    foreign_application = Application(
        user_id=other.id,
        job_id=foreign_job.id,
        stage="interview_1",
        position_order=0,
    )
    db_session.add(foreign_application)
    await db_session.flush()

    storage = FakeAudioStorage()
    dispatched: list[str] = []

    async def dispatch(job_id) -> None:
        dispatched.append(str(job_id))

    review_module = sys.modules.get("app.api.v1.reviews")
    if review_module is not None:
        monkeypatch.setitem(
            app.dependency_overrides,
            review_module.get_review_storage,
            lambda: storage,
        )
        monkeypatch.setitem(
            app.dependency_overrides,
            review_module.get_review_job_executor,
            lambda: dispatch,
        )
        assert review_module.MAX_AUDIO_BYTES == 150 * 1024 * 1024
        monkeypatch.setattr(review_module, "MAX_AUDIO_BYTES", 64)

    def upload(name: str, content: bytes, content_type: str, *, data=None, auth=headers):
        return client.post(
            "/api/v1/reviews/upload-audio",
            headers=auth,
            data=data,
            files={"file": (name, content, content_type)},
        )

    executable = await upload("malware.exe", b"MZ fake executable", "application/octet-stream")
    text_file = await upload("transcript.txt", b"interview transcript", "text/plain")
    empty_audio = await upload("empty.mp3", b"", "audio/mpeg")
    extension_mismatch = await upload(
        "mismatch.mp3", b"RIFF\x00\x00\x00\x00WAVE", "audio/mpeg"
    )
    oversized = await upload("oversized.mp3", b"ID3" + b"x" * 62, "audio/mpeg")
    assert executable.status_code == 415
    assert text_file.status_code == 415
    assert empty_audio.status_code == 422
    assert extension_mismatch.status_code == 415
    assert oversized.status_code == 413

    foreign_binding = await upload(
        "foreign.mp3",
        b"ID3 audio bytes",
        "audio/mpeg",
        data={"application_id": str(foreign_application.id)},
    )
    assert foreign_binding.status_code == 404
    assert not storage.objects
    assert not dispatched
    owner_id = (await db_session.scalar(
        select(User.id).where(User.email == "audio-validation@example.com")
    ))
    assert owner_id is not None
    assert await db_session.scalar(
        select(func.count(InterviewSession.id)).where(
            InterviewSession.user_id == owner_id,
            InterviewSession.session_kind == "real_audio_review",
        )
    ) == 0

    mp3 = await upload("..\\..\\onsite.mp3", b"ID3" + b"x" * 13, "audio/mpeg")
    m4a = await upload(
        "onsite.m4a", b"\x00\x00\x00\x18ftypM4A \x00\x00\x00\x00", "audio/mp4"
    )
    assert mp3.status_code == 201
    assert m4a.status_code == 201
    assert set(mp3.json()["data"]) == {"session_id", "job_id"}
    assert set(m4a.json()["data"]) == {"session_id", "job_id"}
    assert len(storage.objects) == 2
    assert all(".." not in key for key in storage.objects)
    assert len(dispatched) == 2
    sessions = list(
        (
            await db_session.scalars(
                select(InterviewSession).where(
                    InterviewSession.user_id == owner_id,
                    InterviewSession.session_kind == "real_audio_review",
                )
            )
        ).all()
    )
    assert {session.status for session in sessions} == {"evaluating"}
    jobs = list(
        (
            await db_session.scalars(
                select(AsyncJob).where(
                    AsyncJob.user_id == owner_id,
                    AsyncJob.job_type == "asr_transcribe",
                )
            )
        ).all()
    )
    assert len(jobs) == 2
    assert {job.status for job in jobs} == {"pending"}
    assert all(job.payload["storage_key"] in storage.objects for job in jobs)
