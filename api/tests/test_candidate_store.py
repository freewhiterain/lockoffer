from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from app.providers.question_search import WebQuestion
from app.services.interview_engine.candidate_store import (
    last_fetch,
    list_candidates,
    save_candidates,
    set_feedback,
)

NOW = datetime(2026, 12, 17, tzinfo=UTC)
ROLE = "芯片验证"


def _question(index: int, title: str = "芯片验证面试题") -> WebQuestion:
    return WebQuestion(
        question_text=f"如何对包含 {index} 个通道的设备进行功能验证？",
        source_title=title,
        source_url=f"https://example.org/questions/{index}",
    )


async def _owner(db: AsyncSession, name: str = "first") -> User:
    user = User(email=f"{name}@example.org", name=name, password_hash="hash")
    db.add(user)
    await db.flush()
    return user


async def test_refetch_coalesces_duplicates_without_resetting_feedback(
    db_session: AsyncSession,
) -> None:
    db = db_session
    scope = {"user_id": (await _owner(db)).id, "role_key": ROLE}
    assert await last_fetch(db, **scope) is None
    q = _question(2)
    await save_candidates(db, **scope, candidates=[q, q], now=NOW)
    [row] = await list_candidates(db, **scope, now=NOW)
    await set_feedback(db, user_id=row.user_id, candidate_id=row.id, feedback="incorrect")
    tomorrow = NOW + timedelta(days=1)
    await save_candidates(db, **scope, candidates=[_question(2, "新出处")], now=tomorrow)
    await save_candidates(db, **scope, candidates=[q], now=NOW)
    assert await last_fetch(db, **scope) == tomorrow
    assert await list_candidates(db, **scope, now=tomorrow) == []
    restored = await set_feedback(db, user_id=row.user_id, candidate_id=row.id, feedback=None)
    assert restored is not None and restored.feedback is None
    [visible] = await list_candidates(db, **scope, now=tomorrow)
    assert visible.id == row.id
    assert visible.source_title == "新出处"


async def test_feedback_and_cache_are_private_to_the_user_and_role(
    db_session: AsyncSession,
) -> None:
    db = db_session
    a, b = await _owner(db), await _owner(db, "second")
    for owner, role in [(a, ROLE), (b, ROLE), (a, "硬件测试")]:
        await save_candidates(
            db, user_id=owner.id, role_key=role, candidates=[_question(3)], now=NOW
        )
    [item] = await list_candidates(db, user_id=a.id, role_key=ROLE, now=NOW)
    assert await set_feedback(db, user_id=b.id, candidate_id=item.id, feedback="useful") is None
    await set_feedback(db, user_id=a.id, candidate_id=item.id, feedback="irrelevant")
    assert not await list_candidates(db, user_id=a.id, role_key=ROLE, now=NOW)
    for owner, role in [(b, ROLE), (a, "硬件测试")]:
        [other] = await list_candidates(db, user_id=owner.id, role_key=role, now=NOW)
        assert other.id != item.id and other.feedback is None
    assert await last_fetch(db, user_id=b.id, role_key="硬件测试") is None
    await db.execute(delete(User).where(User.id == a.id))
    assert await last_fetch(db, user_id=a.id, role_key=ROLE) is None
    assert await last_fetch(db, user_id=b.id, role_key=ROLE) == NOW


async def test_useful_outlives_cache_and_ranks_above_recent_unrated_questions(
    db_session: AsyncSession,
) -> None:
    db = db_session
    scope = {"user_id": (await _owner(db)).id, "role_key": ROLE}
    await save_candidates(db, **scope, candidates=[_question(1), _question(2)], now=NOW)
    good, _ = await list_candidates(db, **scope, now=NOW)
    await set_feedback(db, user_id=good.user_id, candidate_id=good.id, feedback="useful")
    later = NOW + timedelta(days=7)
    assert await list_candidates(db, **scope, now=later) == [good]
    await save_candidates(db, **scope, candidates=[_question(i) for i in range(3, 55)], now=later)
    results = await list_candidates(db, **scope, now=later)
    assert len(results) == 50
    assert results[0].id == good.id
    assert results == await list_candidates(db, **scope, now=later)


async def test_storage_rejects_unknown_feedback(db_session: AsyncSession) -> None:
    db = db_session
    scope = {"user_id": (await _owner(db)).id, "role_key": ROLE}
    await save_candidates(db, **scope, candidates=[_question(1)], now=NOW)
    [row] = await list_candidates(db, **scope, now=NOW)
    with pytest.raises(IntegrityError):
        await set_feedback(db, user_id=row.user_id, candidate_id=row.id, feedback="verified")
