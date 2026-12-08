from __future__ import annotations

import asyncio
from pathlib import Path, PurePosixPath
from typing import Any, Protocol

import boto3

from app.core.config import Settings, get_settings


class StorageProvider(Protocol):
    async def put(
        self, key: str, content: bytes, content_type: str = "application/octet-stream"
    ) -> str: ...

    async def get(self, key: str) -> bytes: ...

    async def delete(self, key: str) -> None: ...


class LocalStorageProvider:
    def __init__(self, root: str | Path) -> None:
        self._root = Path(root).expanduser().resolve()

    def _path(self, key: str) -> tuple[Path, str]:
        normalized = key.replace("\\", "/")
        relative = PurePosixPath(normalized)
        if (
            not normalized
            or "\0" in normalized
            or relative.is_absolute()
            or any(part in {"", ".", ".."} for part in relative.parts)
        ):
            raise ValueError("storage key must be a safe relative storage key")
        destination = self._root.joinpath(*relative.parts).resolve()
        if not destination.is_relative_to(self._root):
            raise ValueError("storage key must be a safe relative storage key")
        return destination, relative.as_posix()

    async def put(
        self, key: str, content: bytes, content_type: str = "application/octet-stream"
    ) -> str:
        del content_type
        destination, normalized = self._path(key)
        await asyncio.to_thread(destination.parent.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(destination.write_bytes, content)
        return normalized

    async def get(self, key: str) -> bytes:
        destination, _ = self._path(key)
        return await asyncio.to_thread(destination.read_bytes)

    async def delete(self, key: str) -> None:
        destination, _ = self._path(key)
        await asyncio.to_thread(destination.unlink, missing_ok=True)


class S3StorageProvider:
    def __init__(
        self,
        *,
        bucket: str,
        region: str | None = None,
        endpoint_url: str | None = None,
        client: Any | None = None,
    ) -> None:
        if not bucket:
            raise ValueError("S3_BUCKET is required when STORAGE_PROVIDER=s3")
        self._bucket = bucket
        self._client = client or boto3.client(
            "s3", region_name=region, endpoint_url=endpoint_url
        )

    async def put(
        self, key: str, content: bytes, content_type: str = "application/octet-stream"
    ) -> str:
        await asyncio.to_thread(
            self._client.put_object,
            Bucket=self._bucket,
            Key=key,
            Body=content,
            ContentType=content_type,
        )
        return key

    async def get(self, key: str) -> bytes:
        response = await asyncio.to_thread(
            self._client.get_object, Bucket=self._bucket, Key=key
        )
        body = response["Body"]
        try:
            return await asyncio.to_thread(body.read)
        finally:
            await asyncio.to_thread(body.close)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._client.delete_object, Bucket=self._bucket, Key=key)


def create_storage_provider(
    settings: Settings | None = None,
    *,
    s3_client: Any | None = None,
) -> StorageProvider:
    settings = settings or get_settings()
    if settings.storage_provider == "local":
        return LocalStorageProvider(settings.local_storage_dir)
    return S3StorageProvider(
        bucket=settings.s3_bucket or "",
        region=settings.s3_region,
        endpoint_url=settings.s3_endpoint_url,
        client=s3_client,
    )
