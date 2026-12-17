import logging
from collections.abc import Iterable

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.responses import APIError
from app.models import Base
from app.providers.storage import StorageProvider

logger = logging.getLogger(__name__)


async def _discard_upload(storage: StorageProvider, key: str) -> None:
    try:
        await storage.delete(key)
    except Exception:
        logger.exception("Could not clean up an uncommitted upload: %s", key)


async def commit_upload(
    db: AsyncSession,
    storage: StorageProvider,
    *,
    key: str,
    content: bytes,
    content_type: str | None,
    records: Iterable[Base],
    storage_error: str,
) -> None:
    """Write to a fresh key, then commit its metadata and queued job together."""
    try:
        await storage.put(key, content, content_type or "application/octet-stream")
    except Exception as exc:
        # A provider may fail after writing part of the file.
        await _discard_upload(storage, key)
        raise APIError(503, 50301, storage_error) from exc

    # Keep response building and task dispatch outside the compensation boundary.
    try:
        db.add_all(records)
        await db.commit()
    except Exception:
        try:
            await db.rollback()
        except Exception:
            logger.exception("Could not roll back upload transaction: %s", key)
        await _discard_upload(storage, key)
        raise
