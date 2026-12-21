"""Select the default interview résumé without changing document history."""

from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.responses import APIError
from app.models import Resume


async def lock_selection(db: AsyncSession, user_id: UUID) -> None:
    # A row lock cannot serialize two first documents. Acquire this before
    # locking any individual résumé, including on edit, restore and deletion.
    await db.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"resume-primary:{user_id}", 0)))
    )


def _has_content(content: dict[str, Any]) -> bool:
    # An empty template can already include identifiers and contact details.
    if (content.get("basics") or {}).get("headline"):
        return True
    for section in ("education", "projects", "internships", "skills", "awards"):
        for row in content.get(section) or []:
            if not isinstance(row, dict):
                continue
            if any(
                row.get(key)
                for key in ("school", "degree", "company", "role", "name", "items", "title")
            ):
                return True
            if any(row.get("tech_stack") or []) or any(row.get("highlights") or []):
                return True
            if any(b.get("text") for b in row.get("bullets") or [] if isinstance(b, dict)):
                return True
    return False


async def _set_primary(db: AsyncSession, user_id: UUID, chosen_id: UUID) -> None:
    await db.execute(
        update(Resume)
        .where(
            Resume.user_id == user_id,
            Resume.is_primary.is_(True) | (Resume.id == chosen_id),
        )
        .values(is_primary=Resume.id == chosen_id, updated_at=Resume.updated_at)
    )


async def select_primary(db: AsyncSession, resume: Resume) -> bool:
    if not _has_content(resume.content_json):
        raise APIError(422, 42201, "请先填写求职意向、学习经历或专业技能，再设为主简历")
    if resume.is_primary:
        return False
    await _set_primary(db, resume.user_id, resume.id)
    return True


async def maintain_primary(db: AsyncSession, resume: Resume, *, deleting: bool = False) -> None:
    """Keep the user's choice until it is removed or emptied."""
    owner = Resume.user_id == resume.user_id
    if not deleting and _has_content(resume.content_json):
        if not resume.is_primary:
            current = select(Resume.id).where(owner, Resume.is_primary.is_(True)).limit(1)
            resume.is_primary = await db.scalar(current) is None
        return
    if not resume.is_primary:
        return
    resume.is_primary = False
    candidates = await db.stream(
        select(Resume.id, Resume.content_json)
        .where(owner, Resume.id != resume.id)
        .order_by(Resume.updated_at.desc(), Resume.id)
        .execution_options(yield_per=10)
    )
    try:
        async for key, content in candidates:
            if _has_content(content):
                await _set_primary(db, resume.user_id, key)
                break
    finally:
        await candidates.close()
