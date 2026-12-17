from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.api.v1.library import get_library_job_executor, get_library_storage
from app.main import app
from app.models import AsyncJob, LibraryDocument
from app.providers.storage import LocalStorageProvider

DOCUMENTS = "/api/v1/library/documents"
NOTES = {"file": ("notes.md", b"# Interview notes", "text/markdown")}


@pytest.fixture
async def uploads(client, monkeypatch, tmp_path):
    registration = await client.post(
        "/api/v1/auth/register",
        json={"name": "Reader", "email": "reader@example.com", "password": "ValidPass123"},
    )
    assert registration.status_code == 201
    token = registration.json()["data"]["access_token"]
    storage = LocalStorageProvider(tmp_path)
    dispatch = AsyncMock()
    monkeypatch.setitem(app.dependency_overrides, get_library_storage, lambda: storage)
    monkeypatch.setitem(app.dependency_overrides, get_library_job_executor, lambda: dispatch)
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url=client.base_url,
        headers={"Authorization": f"Bearer {token}"},
    ) as uploader:
        yield uploader, storage, dispatch


@pytest.mark.parametrize("failure", ["storage", "commit"])
async def test_failed_upload_leaves_no_document_job_or_file(
    uploads, db_session, monkeypatch, tmp_path, failure
):
    client, storage, dispatch = uploads
    put = storage.put

    async def interrupted_write(key, content, content_type):
        await put(key, content[:4], content_type)
        raise OSError("partial write")

    async def failed_commit():
        await db_session.flush()
        raise RuntimeError("commit failed")

    if failure == "storage":
        monkeypatch.setattr(storage, "put", interrupted_write)
        expected = (503, 50301)
    else:
        monkeypatch.setattr(db_session, "commit", failed_commit)
        expected = (500, 50001)

    response = await client.post(DOCUMENTS, files=NOTES)
    dispatch.assert_not_awaited()
    assert await db_session.scalar(select(LibraryDocument.id)) is None
    assert await db_session.scalar(select(AsyncJob.id)) is None
    assert not list(tmp_path.rglob("*.md"))
    body = response.json()
    assert (response.status_code, body["code"]) == expected
    assert body["request_id"] and body["message"]


async def test_cleanup_failure_does_not_mask_storage_error(uploads, monkeypatch, caplog):
    client, storage, dispatch = uploads
    monkeypatch.setattr(storage, "put", AsyncMock(side_effect=OSError("write failed")))
    monkeypatch.setattr(storage, "delete", AsyncMock(side_effect=OSError("cleanup failed")))
    response = await client.post(DOCUMENTS, files=NOTES)
    assert response.status_code == 503
    assert response.json()["code"] == 50301
    assert "cleanup failed" in caplog.text
    assert "cleanup failed" not in response.text
    storage.delete.assert_awaited_once_with(storage.put.await_args.args[0])
    dispatch.assert_not_awaited()


async def test_committed_document_survives_failed_readback(uploads, db_session, monkeypatch):
    client, storage, dispatch = uploads
    monkeypatch.setattr(db_session, "refresh", AsyncMock(side_effect=TimeoutError("readback")))
    response = await client.post(DOCUMENTS, files=NOTES)
    document = await db_session.scalar(select(LibraryDocument))
    assert document is not None
    assert await storage.get(document.file_url) == NOTES["file"][1]
    assert response.status_code == 201
    data = response.json()["data"]
    assert data["document"]["id"] == str(document.id)
    assert data["document"]["created_at"] and data["document"]["updated_at"]
    job = await db_session.get(AsyncJob, UUID(data["job_id"]))
    assert job.payload["document_id"] == str(document.id)
    dispatch.assert_awaited_once_with(job.id)
