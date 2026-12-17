"""Real HTTP limits, tied timestamps and bounded chat history on a disposable database."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

from sqlalchemy import insert, select

from app.api.v1 import speech
from app.api.v1.chat import get_chat_llm
from app.api.v1.library import get_library_job_executor, get_library_storage
from app.main import app
from app.models import ChatMessage, ChatThread, JobDescription, LibraryDocument, Resume
from app.providers.llm import MockLLMProvider
from app.providers.speech import TranscriptSegment
from app.providers.storage import LocalStorageProvider
from app.services.rag.chunker import MAX_DOCUMENT_BYTES
from app.services.rag.preview import PREVIEW_CHARS
from app.services.resume_ai.parser import MAX_RESUME_FILE_BYTES

CREATED_AT = datetime(2026, 1, 1, tzinfo=UTC)
DOCUMENTS = "/api/v1/library/documents"


async def test_resume_import_at_limit_and_one_byte_over(client, api_user, db_session):
    path = "/api/v1/resumes/import"
    body = "# 周行\n## 专业技能\nPython\n".encode().ljust(MAX_RESUME_FILE_BYTES, b" ")
    over = await client.post(path, files={"file": ("resume.txt", body + b"x", "text/plain")})
    assert (over.status_code, over.json()["code"]) == (413, 41301)

    accepted = await client.post(path, files={"file": ("resume.txt", body, "text/plain")})
    assert accepted.status_code == 201, accepted.text
    data = accepted.json()["data"]
    assert data["content_json"]["skills"][0]["items"] == "Python"
    ids = await db_session.scalars(select(Resume.id).where(Resume.user_id == api_user.id))
    assert list(ids) == [UUID(data["id"])]


async def test_transcription_limit_checked_before_provider_call(
    client, api_user, monkeypatch, tmp_path
):
    received = []

    async def transcribe(audio, **kwargs):
        received.append(len(audio))
        return [TranscriptSegment(start_seconds=0, end_seconds=1, speaker="A", text="测试")]

    provider = SimpleNamespace(transcribe=transcribe)
    monkeypatch.setattr(speech, "create_user_asr_provider", lambda *_: provider)

    async def post(size):
        with (tmp_path / "audio.wav").open("w+b") as recording:
            recording.truncate(size)
            return await client.post(
                "/api/v1/speech/transcribe",
                data={"provider": "local_sensevoice"},
                files={"file": ("audio.wav", recording, "audio/wav")},
            )

    over = await post(speech.MAX_ASR_AUDIO_BYTES + 1)
    assert (over.status_code, over.json()["code"]) == (413, 41301)
    assert not received
    accepted = await post(speech.MAX_ASR_AUDIO_BYTES)
    assert accepted.status_code == 200 and accepted.json()["data"]["text"] == "测试"
    assert received == [speech.MAX_ASR_AUDIO_BYTES]


async def test_max_document_preserves_utf8_preview_and_dispatches_once(
    client, api_user, db_session, tmp_path, monkeypatch
):
    storage = LocalStorageProvider(tmp_path)
    dispatch = AsyncMock()
    monkeypatch.setitem(app.dependency_overrides, get_library_storage, lambda: storage)
    monkeypatch.setitem(app.dependency_overrides, get_library_job_executor, lambda: dispatch)

    # The preview's read-ahead ends inside the next four-byte character.
    expected = "𠮷" * PREVIEW_CHARS
    content = (expected + "🌍").encode().ljust(MAX_DOCUMENT_BYTES, b" ")
    uploaded = await client.post(DOCUMENTS, files={"file": ("notes.txt", content, "text/plain")})
    assert uploaded.status_code == 201, uploaded.text
    data = uploaded.json()["data"]
    dispatch.assert_awaited_once_with(UUID(data["job_id"]))
    document = await db_session.scalar(
        select(LibraryDocument).where(LibraryDocument.user_id == api_user.id)
    )
    assert document.file_size_bytes == MAX_DOCUMENT_BYTES
    assert (tmp_path / document.file_url).stat().st_size == MAX_DOCUMENT_BYTES

    preview = await client.get(f"{DOCUMENTS}/{document.id}/preview")
    assert preview.status_code == 200
    assert preview.json()["data"]["content"] == expected


async def test_long_chat_uses_latest_twelve_and_preserves_the_full_transcript(
    client, api_user, db_session, monkeypatch
):
    llm = MockLLMProvider(["收到"])
    monkeypatch.setitem(app.dependency_overrides, get_chat_llm, lambda: llm)
    thread = ChatThread(user_id=api_user.id, title="长对话")
    db_session.add(thread)
    await db_session.flush()
    path = f"/api/v1/chat/threads/{thread.id}/messages"
    prior = [
        {
            "id": UUID(int=i + 1),
            "thread_id": thread.id,
            "created_at": CREATED_AT,
            "role": "user" if i % 2 == 0 else "assistant",
            "content": f"第 {i} 条消息",
        }
        for i in range(2000)
    ]
    await db_session.execute(insert(ChatMessage), list(reversed(prior)))
    await db_session.commit()

    current = "问" * 12_000
    rejected = await client.post(path, json={"content": current + "！"})
    assert rejected.status_code == 400
    assert not llm.requests

    accepted = await client.post(path, json={"content": current})
    assert accepted.status_code == 200 and "event: done" in accepted.text
    (request,) = llm.requests
    turns = [message for message in request if message["role"] != "system"]
    assert len(turns) == 13
    for actual, expected in zip(turns[:-1], prior[-12:], strict=True):
        assert actual["role"] == expected["role"]
        assert expected["content"] in actual["content"]
    assert turns[-1]["content"].count(current) == 1

    history = []
    params = {"limit": 500}
    for page_size in (500, 500, 500, 500, 2):
        page = (await client.get(path, params=params)).json()["data"]
        assert len(page["items"]) == page_size
        history[:0] = [message["content"] for message in page["items"]]
        params["before_id"] = page["next_before_id"]
    assert params["before_id"] is None
    assert history == [row["content"] for row in prior] + [current, "收到"]


async def test_jobs_with_same_import_time_appear_once_across_pages(client, api_user, db_session):
    rows = [
        {
            "id": UUID(int=i),
            "user_id": api_user.id,
            "company": "合成样本",
            "title": f"后端岗位 {i}",
            "role_category": "backend",
            "created_at": CREATED_AT,
            "raw_text": "后端开发工程师",
            "parsed_requirements": [],
        }
        for i in range(1, 1004)
    ]
    await db_session.execute(insert(JobDescription), rows)
    await db_session.commit()

    seen = []
    for page in range(1, 12):
        response = await client.get("/api/v1/jobs", params={"page": page, "page_size": 100})
        data = response.json()["data"]
        assert data["total"] == len(rows)
        assert len(data["items"]) == (100 if page <= 10 else 3)
        seen.extend(item["id"] for item in data["items"])
    assert len(set(seen)) == len(rows)
    assert set(seen) == {str(row["id"]) for row in rows}


async def test_document_pagination_max_page_and_first_invalid_page(client, api_user):
    last = await client.get(DOCUMENTS, params={"page": 1_000_000, "page_size": 100})
    assert last.status_code == 200 and last.json()["data"]["items"] == []
    over = await client.get(DOCUMENTS, params={"page": 1_000_001, "page_size": 100})
    assert (over.status_code, over.json()["code"]) == (400, 40001)
