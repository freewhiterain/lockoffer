import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.models import QuestionCandidate, QuestionReview, User
from app.providers.question_search import fingerprint
from app.scripts.review_questions import execute, parse_args
from app.services.interview_engine.question_editor import ReviewConflict


async def test_pending_decide_history_and_replay_from_operator_file(db_session, tmp_path):
    db = db_session
    prompt = "异步接口的超时和重试如何处理？"
    for _ in range(3):
        user = User(email=f"{uuid4()}@example.org", name="私人信息", password_hash="test")
        db.add(user)
        await db.flush()
        db.add(
            QuestionCandidate(
                user_id=user.id,
                role_key="个人职业规划",
                fingerprint=fingerprint(prompt),
                question_text=prompt,
                source_title="来源标题",
                source_url="https://example.org/p",
                fetched_at=datetime.now(UTC),
                feedback="useful",
                shared_at=datetime.now(UTC),
            )
        )
    await db.commit()
    [item] = (await execute(db, parse_args(["pending"])))["items"]
    assert item["votes"] == 3 and item["question_text"] == prompt
    assert "个人" not in str(item) and "私人" not in str(item)
    await db.commit()
    path = tmp_path / "decision.json"
    args = parse_args(["decide", "--input", str(path)])
    path.write_text(json.dumps(item), encoding="utf8")
    with pytest.raises(ValidationError):
        await execute(db, args)
    path.write_text(
        json.dumps(
            {
                "decision": "reject",
                "fingerprint": item["fingerprint"],
                "reason": "内容不清晰且无法核实",
            }
        ),
        encoding="utf-8-sig",
    )
    response = await execute(db, args)
    assert response["decision"] == "reject" and response["bank_question_id"] is None
    with pytest.raises(ReviewConflict):
        await execute(db, args)
    assert (await execute(db, parse_args(["pending"])))["items"] == []
    [review] = (await execute(db, parse_args(["history"])))["items"]
    assert review["signals"]["votes"] == 3 and prompt not in str(review)
    assert review["review_id"] == response["review_id"]
    assert await db.scalar(select(QuestionReview.id)) == response["review_id"]


async def test_editor_topic_lookup_and_listing_bounds(db_session):
    options = await execute(db_session, parse_args(["topics", "--query", "redis"]))
    assert "redis.persistence" in {item["topic_key"] for item in options["items"]}
    for cmd in (["pending", "--limit", "101"], ["history", "--offset", "-5"], ["decide"]):
        with pytest.raises(SystemExit):
            parse_args(cmd)
