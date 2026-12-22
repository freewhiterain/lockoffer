"""Each project expression grade must be grounded in its own actual follow-up."""

import json

import pytest

from app.models import InterviewSession, InterviewTurn
from app.providers.llm import MockLLMProvider
from app.services.interview_engine import sessions
from app.services.interview_engine.story_clarity import verified_clarity
from app.services.memory_engine.taxonomy import TAXONOMY

QUESTIONS = ["这个项目中你个人负责的部分是什么？", "你当时怎样权衡方案的代价？"]
REPLIES = ["我做过云雀商城项目。", "我帮大家做了一些开发。", "因为人手少，我选了托管方案。"]
FIRST = dict(
    followup_index=1,
    project="云雀商城",
    topic_key="beh.project_ownership",
    quote="我帮大家做了一些开发",
    score=35,
)
SECOND = dict(
    followup_index=2,
    project="云雀商城",
    topic_key="beh.tradeoff",
    quote="因为人手少，我选了托管方案",
    score=85,
)


def _verified(grades, replies=REPLIES, questions=QUESTIONS):
    rows = verified_clarity(grades, replies=replies, questions=questions)
    return [row.model_dump() for row in rows]


def _output(grades, score="完整", question=None):
    return json.dumps(
        dict(
            score=score,
            needs_followup=bool(question),
            followup_question=question,
            evidence=[],
            improvements=[],
            followup_clarity=grades,
        )
    )


def test_only_controlled_expression_topics_are_accepted_in_actual_order():
    low = FIRST | {"score": 0}
    high = SECOND | {"score": 100}
    assert _verified([high, low]) == [low, high]
    for item in (low, high):
        topic = TAXONOMY[item["topic_key"]]
        assert topic.shared_factor == "beh_story" and not topic.technical


@pytest.mark.parametrize(
    "change",
    [
        {"followup_index": 0},
        {"followup_index": 3},
        {"followup_index": 13},
        {"followup_index": "1"},
        {"followup_index": True},
        {"score": True},
        {"score": "35"},
        {"score": 35.0},
        {"score": -1},
        {"score": 101},
        {"topic_key": "mysql.optimization"},
        {"topic_key": "beh.tradeoff"},
        {"quote": "我帮大"},
        {"quote": "我做过云雀商城项目"},
        {"quote": SECOND["quote"]},
        {"quote": "一些开发。\n因为人手少"},
        {"quote": "我帮大家做了些开发"},
        {"quote": "你个人负责的部分"},
        {"project": "这个项目"},
        {"project": "项目"},
        {"project": None},
        {"reason": "夹带了多余字段"},
    ],
)
def test_unverified_or_malformed_grade_does_not_erase_a_valid_sibling(change):
    assert _verified([FIRST | change, SECOND]) == [SECOND]


def test_ambiguous_or_non_project_evidence_is_excluded():
    assert _verified([FIRST, FIRST | {"score": 99}, SECOND]) == [SECOND]
    assert _verified([FIRST, FIRST | {"score": "35"}, SECOND]) == [SECOND]
    assert _verified([FIRST], questions=["事务隔离有哪些级别？", QUESTIONS[1]]) == []
    assert _verified([FIRST], questions=["Redis 负责什么？", QUESTIONS[1]]) == []
    assert _verified([FIRST], questions=["如果你接手，会怎么分工？", QUESTIONS[1]]) == []
    assert _verified([FIRST], questions=["", QUESTIONS[1]]) == []
    assert _verified([FIRST], replies=REPLIES[:1], questions=[]) == []
    assert _verified([FIRST], replies=[*REPLIES[:2], REPLIES[1]]) == []
    assert (
        _verified(
            [FIRST, SECOND | {"project": "海燕平台"}],
            replies=[*REPLIES[:2], "在海燕平台，" + REPLIES[2]],
        )
        == []
    )


@pytest.mark.parametrize(
    "reply",
    ["我不知道", "请换下一题", "我不想补充了", "我放弃了", "我没有补充了。", "请跳过这个追问。"],
)
def test_declining_is_not_evidence_of_unclear_expression(reply):
    assert _verified([FIRST | {"quote": reply}], replies=[REPLIES[0], reply, REPLIES[2]]) == []


@pytest.mark.parametrize("grades", [None, {}, "invalid", [None, 1], [FIRST] * 13, [FIRST, FIRST]])
async def test_invalid_optional_data_cannot_invalidate_the_rubric_or_trigger_a_retry(grades):
    model = MockLLMProvider([_output(grades, score=["全", "半"])])
    grade = await sessions.evaluate_answer_with_llm(
        question_text="请谈谈你的项目经历。",
        answer_text=REPLIES[0],
        followups=[dict(question=QUESTIONS[0], answer=REPLIES[1])],
        rubric=[dict(point="背景", weight=1), dict(point="做法", weight=1)],
        llm_provider=model,
    )
    assert len(model.requests) == 1 and grade.score == 75 and grade.followup_clarity == []


@pytest.mark.parametrize("mode", ["final", "earlier_demo", "demo", "provisional", "fallback"])
async def test_only_final_model_grade_stores_independent_quotes(
    api_user, db_session, monkeypatch, mode
):
    session = InterviewSession(
        user_id=api_user.id,
        session_kind="mock_interview",
        status="active",
        blueprint_json={"demo_transcript": mode == "earlier_demo"},
    )
    db_session.add(session)
    await db_session.flush()
    turn = InterviewTurn(
        session_id=session.id,
        turn_index=1,
        topic_key="beh.project_ownership",
        quota_type="behavior",
        difficulty_level=2,
        question_text="请谈谈你的项目经历。",
        answer_text="\n".join(REPLIES[:2]),
        followups_json=[
            dict(question=QUESTIONS[0], answer=REPLIES[1]),
            dict(question=QUESTIONS[1], answer=""),
        ],
    )
    db_session.add(turn)
    await db_session.commit()
    question = QUESTIONS[0] if mode == "provisional" else None
    output = _output([SECOND, FIRST], question=question)
    model = MockLLMProvider(["malformed" if mode == "fallback" else output])
    monkeypatch.setattr(sessions, "_evaluation_provider", lambda _: model)
    result = await sessions.answer_turn(
        db_session,
        session_id=session.id,
        turn_id=turn.id,
        user_id=api_user.id,
        answer_text=REPLIES[2],
        expected_followup_index=2,
        demo_transcript=mode == "demo",
    )
    assert len(model.requests) == 1
    assert "独立按当次补答" in model.requests[0][0]["content"]
    await db_session.refresh(turn)
    assert turn.evaluation_json == result["evaluation"]
    if mode == "final":
        assert turn.score == 90 and turn.evaluation_json["followup_clarity"] == [FIRST, SECOND]
    else:
        assert "followup_clarity" not in turn.evaluation_json
