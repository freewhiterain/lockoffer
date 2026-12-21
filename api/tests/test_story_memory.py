import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models import InterviewTurn, MemoryIssue
from app.services.interview_engine.mock_evidence import _turn_observations
from app.services.memory_engine.observer import observe_source
from app.services.memory_engine.recompute import recompute_user_memory
from app.services.memory_engine.source import upsert_source

PROJECT = "云雀商城"
REPLIES = ["我参加了云雀商城项目。", "个人的工作我和大家都有做。", "我们组一起把这个功能完成了。"]
QUESTIONS = ["你个人负责什么？", "你独立交付的部分有哪些？"]
TOPIC = "beh.project_ownership"


def turn():
    return InterviewTurn(
        turn_index=2,
        answer_text="\n".join(REPLIES),
        topic_key=TOPIC,
        difficulty_level=2,
        score=71,
        followups_json=[
            dict(question=q, answer=a) for q, a in zip(QUESTIONS, REPLIES[1:], strict=True)
        ],
        evaluation_json={
            "followup_clarity": [
                dict(
                    project=PROJECT,
                    topic_key=TOPIC,
                    followup_index=i,
                    quote=REPLIES[i][:-1],
                    score=35 + i,
                )
                for i in (1, 2)
            ]
        },
    )


@pytest.mark.parametrize("source_type", ["mock_interview", "real_interview"])
async def test_verified_responses_survive_rebuild_and_issue_retracts(
    db_session, api_user, source_type
):
    ref = uuid4()
    items = _turn_observations(turn(), 1)
    assert len(items[0]["followup_clarity"]) == 2
    payload = dict(session_id=str(ref), observations=items)
    if source_type == "real_interview":
        payload["transcript_hash"] = "0" * 64
    params = dict(
        user_id=api_user.id, source_type=source_type, ref_id=ref, occurred_at=datetime.now(UTC)
    )
    source = await upsert_source(
        db_session, **params, version=1, content_text=json.dumps(payload, ensure_ascii=False)
    )
    rows = await observe_source(db_session, source)
    expected = {str(r.id) for r in rows if r.observation_type == "experience_clarity"}
    assert len(rows) == 3 and len(expected) == 2
    query = select(MemoryIssue).where(
        MemoryIssue.user_id == api_user.id,
        MemoryIssue.issue_type == "story_unclear",
        MemoryIssue.status == "open",
    )
    for _ in range(2):
        await recompute_user_memory(db_session, user_id=api_user.id)
        issue = (await db_session.scalars(query)).one()
        assert set(issue.evidence_ids) == expected
    items[0]["followup_clarity"][-1]["score"] = 90
    await upsert_source(
        db_session, **params, version=2, content_text=json.dumps(payload, ensure_ascii=False)
    )
    await recompute_user_memory(db_session, user_id=api_user.id)
    assert await db_session.scalar(query) is None


@pytest.mark.parametrize(
    "change", ["uncertain", "moved", "missing", "different", "third", "duplicate"]
)
def test_no_story_when_evidence_is_missing_or_out_of_order(change):
    item = turn()
    grades = item.evaluation_json["followup_clarity"]
    if change == "uncertain":
        item.evaluation_json["provisional"] = True
    if change == "moved":
        grades[1]["quote"] = REPLIES[0]
    if change == "missing":
        grades.pop()
    if change == "different":
        grades[1]["project"] = "其他项目"
    if change == "third":
        item.followups_json.append(dict(question="你负责什么", answer="更多补充"))
    if change == "duplicate":
        grades[1]["followup_index"] = 1
    assert not any("followup_clarity" in o for o in _turn_observations(item, 1))
