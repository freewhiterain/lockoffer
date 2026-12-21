from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.responses import APIError
from app.models import User
from app.providers.question_search import WebQuestion
from app.services.interview_engine.candidate_store import (
    DisplayedVote,
    draw_useful,
    last_fetch,
    list_candidates,
    save_candidates,
    set_contribution,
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


async def test_draw_rotates_unique_prompts_across_roles_but_keeps_role_specific_lists(db_session):
    db = db_session
    user = await _owner(db)
    for role, qs in [(ROLE, [_question(1)]), ("硬件", [_question(1), _question(2)])]:
        scope = dict(user_id=user.id, role_key=role)
        await save_candidates(db, **scope, candidates=qs, now=NOW)
        for row in await list_candidates(db, **scope, now=NOW):
            await set_feedback(db, user_id=user.id, candidate_id=row.id, feedback="useful")
    first, count = await draw_useful(db, user_id=user.id, role_key=ROLE)
    assert first.fingerprint == _question(1).fingerprint and count == 1
    for index in [2, 1, 2]:
        row, count = await draw_useful(db, user_id=user.id, role_key=None)
        assert count == 2 and row.fingerprint == _question(index).fingerprint


async def test_unconfirmed_contribution_cannot_replace_another_roles_vote(db_session):
    db = db_session
    user = await _owner(db)
    q = _question(1)
    rows = []
    for role, feedback in [(ROLE, "useful"), ("硬件", "incorrect")]:
        scope = dict(user_id=user.id, role_key=role)
        await save_candidates(db, **scope, candidates=[q], now=NOW)
        [item] = await list_candidates(db, **scope, now=NOW)
        await set_feedback(db, user_id=user.id, candidate_id=item.id, feedback=feedback)
        rows.append(item)
    first, second = rows
    displayed = DisplayedVote(q.question_text, q.source_url, "useful")
    await set_contribution(
        db, user_id=user.id, candidate_id=first.id, enabled=True, displayed=displayed
    )
    shared = first.shared_at
    assert shared is not None
    target = dict(user_id=user.id, candidate_id=second.id)
    with pytest.raises(APIError) as missing:
        await set_contribution(db, **target, enabled=True)
    assert missing.value.status_code == 400
    with pytest.raises(APIError) as stale:
        await set_contribution(db, **target, enabled=True, displayed=displayed)
    assert stale.value.status_code == 409
    await db.refresh(first)
    await db.refresh(second)
    assert first.shared_at == shared and first.feedback == "useful"
    assert second.shared_at is None and second.feedback == "incorrect"


async def test_consent_is_explicit_scoped_and_revoked_on_changed_feedback(db_session):
    db = db_session
    user = await _owner(db)
    other = await _owner(db, "other")
    scope = dict(user_id=user.id, role_key=ROLE)
    q = _question(1)
    await save_candidates(db, **scope, candidates=[q], now=NOW)
    [item] = await list_candidates(db, **scope, now=NOW)
    target = dict(user_id=user.id, candidate_id=item.id)
    displayed = DisplayedVote(q.question_text, q.source_url, None)
    with pytest.raises(APIError) as ex:
        await set_contribution(db, **target, enabled=True, displayed=displayed)
    assert ex.value.status_code == 409
    await set_feedback(db, **target, feedback="useful")
    assert item.shared_at is None
    displayed = DisplayedVote(q.question_text, q.source_url, "useful")
    with pytest.raises(APIError) as ex:
        await set_contribution(
            db, user_id=other.id, candidate_id=item.id, enabled=True, displayed=displayed
        )
    assert ex.value.status_code == 404
    shared = (await set_contribution(db, **target, enabled=True, displayed=displayed)).shared_at
    assert shared is not None
    await set_feedback(db, **target, feedback="useful")
    repeated = await set_contribution(db, **target, enabled=True, displayed=displayed)
    assert repeated.shared_at == shared
    replacement = WebQuestion(q.question_text, "其他来源", "https://other.example.org/q")
    await save_candidates(db, **scope, candidates=[replacement], now=NOW + timedelta(days=2))
    [latest] = await list_candidates(db, **scope, now=NOW + timedelta(days=2))
    assert latest.source_url == q.source_url and latest.shared_at == shared
    await set_feedback(db, **target, feedback="incorrect")
    assert item.shared_at is None
    displayed = DisplayedVote(q.question_text, q.source_url, "incorrect")
    await set_contribution(db, **target, enabled=True, displayed=displayed)
    await set_contribution(db, **target, enabled=False)
    assert item.shared_at is None and item.feedback == "incorrect"
    await set_contribution(db, **target, enabled=True, displayed=displayed)
    await set_feedback(db, **target, feedback=None)
    assert item.shared_at is None


async def test_one_vote_across_roles_and_demo_cannot_contribute(db_session):
    db = db_session
    user = await _owner(db)
    q = _question(1)
    displayed = DisplayedVote(q.question_text, q.source_url, "useful")
    rows = []
    for role in ("验证", "硬件"):
        scope = dict(user_id=user.id, role_key=role)
        await save_candidates(db, **scope, candidates=[q], now=NOW)
        [item] = await list_candidates(db, **scope, now=NOW)
        rows.append(item)
        target = dict(user_id=user.id, candidate_id=item.id)
        await set_feedback(db, **target, feedback="useful")
        await set_contribution(db, **target, enabled=True, displayed=displayed)
    await db.refresh(rows[0])
    assert rows[0].shared_at is None and rows[1].shared_at is not None
    assert rows[0].feedback == "useful"
    await set_contribution(db, user_id=user.id, candidate_id=rows[0].id, enabled=False)
    await db.refresh(rows[1])
    assert rows[1].shared_at is None and rows[1].feedback == "useful"
    user.email = "demo@lockoffer.ai"
    await db.flush()
    with pytest.raises(APIError) as ex:
        await set_contribution(
            db, user_id=user.id, candidate_id=rows[0].id, enabled=True, displayed=displayed
        )
    assert ex.value.status_code == 403
