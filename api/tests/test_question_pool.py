import json
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import delete, select

from app.models import QuestionBankItem, QuestionCandidate, QuestionReview, User
from app.providers.question_search import WebQuestion, fingerprint
from app.services.interview_engine.candidate_store import (
    save_candidates,
    set_contribution,
    set_feedback,
)
from app.services.interview_engine.question_pool import pending_questions

PROMPT = "如何选择 Redis 的持久化模式？"


async def vote(db, feedback="useful", question=PROMPT, *, share=True):
    user = User(email=f"{uuid4()}@example.org", name="私人姓名", password_hash="test")
    db.add(user)
    await db.flush()
    await save_candidates(
        db,
        user_id=user.id,
        role_key="私人的求职方向",
        now=datetime.now(UTC),
        candidates=[WebQuestion(question, "面试记录", "https://qa.example.org/secret?user=7")],
    )
    item = await db.scalar(select(QuestionCandidate).where(QuestionCandidate.user_id == user.id))
    target = dict(user_id=user.id, candidate_id=item.id)
    await set_feedback(db, **target, feedback=feedback)
    if share:
        await set_contribution(db, **target, enabled=True)
    return target


async def test_aggregation_hides_private_data_and_tracks_consent_and_deletion(db_session):
    db = db_session
    await vote(db, "incorrect", share=False)
    await vote(db)
    await vote(db, question="如何选择REDIS的持久化模式?")
    assert not await pending_questions(db)
    last = await vote(db, "irrelevant")
    [item] = await pending_questions(db)
    assert item["fingerprint"] == fingerprint(PROMPT)
    assert item["votes"] == 3 and item["useful"] == 2
    assert item["incorrect"] == 0 and item["irrelevant"] == 1
    assert item["quality_score"] == 60 and item["can_publish"]
    assert item["domains"] == ["qa.example.org"]
    data = json.dumps(item, ensure_ascii=False)
    for value in (
        "私人",
        "secret",
        "user",
        "面试记录",
        str(last["user_id"]),
        str(last["candidate_id"]),
    ):
        assert value not in data
    await set_contribution(db, **last, enabled=False)
    assert not await pending_questions(db)
    await set_contribution(db, **last, enabled=True)
    await db.execute(delete(User).where(User.id == last["user_id"]))
    assert not await pending_questions(db)
    assert not await db.scalar(select(QuestionBankItem))


async def test_rank_reports_and_suppress_reviewed_and_published_duplicates(db_session):
    db = db_session
    other = "如何解释 MySQL 的联合索引失效？"
    for rating in ["useful", "incorrect", "irrelevant"]:
        await vote(db, rating)
        await vote(db, question=other)
    first, second = await pending_questions(db)
    assert first["question_text"] == other and first["quality_score"] == 80
    assert second["incorrect"] == 1 and not second["can_publish"]
    assert second["quality_score"] < 40
    assert await pending_questions(db, offset=1, limit=1) == [second]
    db.add(
        QuestionReview(
            fingerprint=second["fingerprint"],
            decision="practice",
            reason="人工核对后编写",
            signals={},
            role_key="数据库",
            practice_text=other,
            published_fingerprint=fingerprint(other),
        )
    )
    await db.flush()
    assert not await pending_questions(db)
