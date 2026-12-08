from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


async def request_memory_recalculation(db: AsyncSession, user_id: UUID) -> None:
    """Publish a transactional PostgreSQL signal for the memory worker (M4)."""
    await db.execute(select(func.pg_notify("lockoffer_memory_recalculate", str(user_id))))
