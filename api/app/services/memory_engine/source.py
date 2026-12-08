from __future__ import annotations

from datetime import datetime
from hashlib import sha256
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import MemorySource

RELIABILITY_WEIGHTS: dict[str, float] = {
    "real_interview": 1.0,
    "mock_interview": 0.8,
    "resume_claim": 0.3,
    "self_check": 0.3,
    "jd_target": 0.0,
    "library_doc": 0.0,
}


def build_source_key(user_id: UUID, source_type: str, ref_id: UUID, version: int) -> str:
    canonical = f"{user_id}:{source_type}:{ref_id}:{version}"
    return sha256(canonical.encode("utf-8")).hexdigest()


async def upsert_source(
    db: AsyncSession,
    *,
    user_id: UUID,
    source_type: str,
    ref_id: UUID,
    version: int,
    occurred_at: datetime,
    content_text: str,
) -> MemorySource:
    reliability = RELIABILITY_WEIGHTS.get(source_type)
    if reliability is None:
        raise ValueError("unsupported memory source type")
    if version < 1:
        raise ValueError("memory source version must be positive")
    if occurred_at.tzinfo is None or occurred_at.utcoffset() is None:
        raise ValueError("memory source occurred_at must be timezone-aware")
    if not content_text.strip():
        raise ValueError("memory source content must not be empty")

    identity = f"{user_id}:{source_type}:{ref_id}"
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(identity, 0))))
    source_key = build_source_key(user_id, source_type, ref_id, version)
    existing = await db.scalar(
        select(MemorySource).where(
            MemorySource.source_key == source_key,
            MemorySource.user_id == user_id,
        )
    )
    if existing is not None:
        if existing.content_text != content_text or existing.occurred_at != occurred_at:
            raise ValueError("a memory source version cannot be replaced in place")
        return existing

    versions = list(
        (
            await db.scalars(
                select(MemorySource)
                .where(
                    MemorySource.user_id == user_id,
                    MemorySource.source_type == source_type,
                    MemorySource.ref_id == ref_id,
                )
                .order_by(MemorySource.version)
            )
        ).all()
    )
    if any(source.version > version for source in versions):
        raise ValueError("a superseded memory source version cannot be restored")
    await db.execute(
        update(MemorySource)
        .where(
            MemorySource.user_id == user_id,
            MemorySource.source_type == source_type,
            MemorySource.ref_id == ref_id,
            MemorySource.version < version,
        )
        .values(is_superseded=True)
    )
    source = MemorySource(
        source_key=source_key,
        user_id=user_id,
        source_type=source_type,
        ref_id=ref_id,
        version=version,
        reliability=reliability,
        occurred_at=occurred_at,
        content_text=content_text,
        is_superseded=False,
    )
    db.add(source)
    await db.flush()
    return source
