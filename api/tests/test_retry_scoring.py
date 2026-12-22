import json
from unittest.mock import AsyncMock

import pytest

from app.models import InterviewSession, InterviewTurn
from app.providers.llm import MockLLMProvider
from app.services.interview_engine.retry import (
    RetryQuestion,
    _evaluate_retry,
    _generate_retry_question,
)
from app.services.interview_engine.sessions import score_answer


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("beh.conflict", "分歧"),
        ("beh.motivation", "岗位"),
        ("pm.requirement", "用户"),
        ("design.handoff", "设计"),
        ("ops.retention", "运营"),
        ("react.concurrent", "页面"),
        ("data.quality", "数据"),
    ],
)
async def test_offline_retry_matches_the_subject(key: str, expected: str):
    session = InterviewSession(interview_type="hr" if key.startswith("beh.") else "tech_1")
    turn = InterviewTurn(topic_key=key, turn_index=1, question_text="请介绍你的项目。")
    text = await _generate_retry_question(turn, session, provider=MockLLMProvider())
    assert expected in text and "请求量" not in text
    assert 20 <= len(text) <= 160


@pytest.fixture
def bank_turn():
    rubric = [
        {"point": "AOF", "detail": "fsync", "weight": 60},
        {"point": "RDB", "detail": "快照", "weight": 40},
    ]
    question = "Redis 的 AOF 和 RDB 有什么区别？"
    turn = InterviewTurn(
        topic_key="redis.persistence",
        question_text=question,
        answer_text="只知道 AOF。",
        turn_index=1,
        score=52,
    )
    slot = {
        "order": 1,
        "question_text": question,
        "topic_key": turn.topic_key,
        "rubric": rubric,
        "reference_outline": "对比两个恢复窗口。",
    }
    session = InterviewSession(
        session_kind="mock_interview", interview_type="tech_1", blueprint_json={"slots": [slot]}
    )
    return session, turn, slot


@pytest.mark.parametrize("bad", ["60%", False, 0, -10, None, 1.5])
def test_invalid_legacy_rubric_falls_back_as_a_whole(bank_turn, bad):
    session, turn, slot = bank_turn
    turn.retry_question_text = "沿用原题条件，AOF 和 RDB 如何权衡？"
    slot["rubric"][0]["weight"] = bad
    answer = "AOF 追加操作，RDB 保存快照。"
    assert score_answer(answer, rubric=slot["rubric"]) == score_answer(answer)
    paired = _evaluate_retry(session, turn, answer)["same_scale"]
    assert paired["method"] == "answer_structure"
    assert paired["retry_score"] == score_answer(answer)[0]


def test_positive_integer_text_uses_same_rubric_for_both_attempts(bank_turn):
    session, turn, slot = bank_turn
    turn.retry_question_text = "沿用原题条件，AOF 和 RDB 如何权衡？"
    expected = score_answer(turn.answer_text, rubric=slot["rubric"])[0]
    slot["rubric"][0]["weight"] = "60"
    result = _evaluate_retry(session, turn, turn.answer_text)["same_scale"]
    assert result["method"] == "rubric"
    assert result["initial_score"] == result["retry_score"] == expected


async def test_shared_rubric_requires_a_retry_preserving_the_original_scope(bank_turn):
    session, turn, slot = bank_turn
    llm = MockLLMProvider(
        [json.dumps({"question_text": "如何用同一个 Redis 集群降低缓存击穿风险并验证效果？"})]
    )
    turn.retry_question_text = await _generate_retry_question(turn, session, provider=llm)
    assert all(point["point"] in turn.retry_question_text for point in slot["rubric"])
    answer = "AOF 记录操作，RDB 保存快照，恢复窗口不同。"
    evaluation = _evaluate_retry(session, turn, answer)
    baseline, _ = score_answer(turn.answer_text, rubric=slot["rubric"])
    expected, _ = score_answer(answer, rubric=slot["rubric"])
    assert evaluation["score"] == expected
    assert evaluation["same_scale"] == {
        "method": "rubric",
        "initial_score": baseline,
        "retry_score": expected,
        "delta": expected - baseline,
    }
    assert evaluation["reference_answer"] == slot["reference_outline"]
    assert turn.score == 52


@pytest.mark.parametrize("invalid", ["other_topic", "other_question", "legacy", "bad_weight"])
async def test_unrelated_criteria_are_not_used_for_the_comparison(bank_turn, invalid):
    session, turn, slot = bank_turn
    turn.retry_question_text = await _generate_retry_question(
        turn, session, provider=MockLLMProvider()
    )
    if invalid == "other_topic":
        slot["topic_key"] = "mysql.index"
    elif invalid == "other_question":
        slot["question_text"] = "解释 Redis 主从同步。"
    elif invalid == "bad_weight":
        slot["rubric"][0]["weight"] = "bad"
    else:
        turn.retry_question_text = "请只讨论如何降低内存占用。"
    answer = "换一个角度讨论数据丢失风险。"
    evaluation = _evaluate_retry(session, turn, answer)
    assert evaluation["same_scale"]["method"] == "answer_structure"
    assert evaluation["same_scale"]["initial_score"] == score_answer(turn.answer_text)[0]
    assert evaluation["score"] == score_answer(answer)[0]
    assert "reference_answer" not in evaluation


@pytest.mark.parametrize("invalid", [None, "unrelated", "copy", "timeout"])
async def test_open_retry_accepts_specific_terms_and_falls_back_to_original_task(invalid):
    from app.providers.llm import OpenAICompatibleProvider

    session = InterviewSession(interview_type="tech_1")
    question = "你会怎样权衡 RDB 和 AOF 之间的数据丢失窗口和恢复速度？"
    turn = InterviewTurn(
        topic_key="redis.persistence",
        turn_index=1,
        question_text=question,
        answer_text="我不知道。",
    )
    provider = OpenAICompatibleProvider(
        base_url="https://example.test", api_key="", default_model="test"
    )
    variant = "如果 RDB 和 AOF 同时开启，重启时应该怎么读取数据？"
    llm_question = {
        "unrelated": "如果订单表需要增加一个新的索引，你打算如何设计并验证效果？",
        "copy": question.replace("？", "。"),
    }.get(invalid, variant)
    provider.complete_structured = AsyncMock(return_value=RetryQuestion(question_text=llm_question))
    if invalid == "timeout":
        provider.complete_structured.side_effect = TimeoutError
    text = await _generate_retry_question(turn, session, provider=provider)
    provider.complete_structured.assert_awaited_once()
    if invalid:
        assert question in text and text != question
    else:
        assert text == variant
