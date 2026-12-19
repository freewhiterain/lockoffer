"""The grader classifies evidence. Only the application calculates percentages."""

import json
from typing import get_args

import pytest

from app.providers.llm import MockLLMProvider
from app.services.interview_engine.assessment import BANDS, GRADING_SCALE, Band, resolve_score
from app.services.interview_engine.evaluation import evaluate_answer_with_llm


def test_every_open_band_has_one_documented_value():
    assert set(get_args(Band)) == set(BANDS)
    for label, score in BANDS.items():
        assert f"{label}{score}" in GRADING_SCALE
        assert resolve_score(label, []) == score
    assert BANDS["仅分析"] < 65 <= BANDS["可行但漏项"] < BANDS["完整"]


@pytest.mark.parametrize(
    ("weights", "marks", "expected"),
    [
        ([2, 1], ["全", "无"], 67),
        ([1, 2], ["全", "无"], 33),
        ([1, 3, 6], ["无", "半", "全"], 75),
        ([1, 2, 9], ["半", "半", "半"], 50),
        ([1, 1], ["无", "无"], 0),
        ([10**100, 1], ["全", "全"], 100),
    ],
)
def test_credit_uses_original_order_and_sum_of_weights(weights, marks, expected):
    assert resolve_score(marks, [{"weight": w} for w in weights]) == expected


@pytest.mark.parametrize(
    ("marks", "length"),
    [("完整", 2), ([], 0), (["半"], 0), (["全"], 2), (["全", "半"], 1)],
)
def test_incomplete_or_incompatible_marks_cannot_change_the_denominator(marks, length):
    with pytest.raises(ValueError):
        resolve_score(marks, [{"weight": 1}] * length)


def _model(score):
    return MockLLMProvider(
        [
            json.dumps(
                dict(
                    score=score,
                    evidence=[],
                    improvements=[],
                    needs_followup=False,
                    followup_question=None,
                )
            )
        ]
    )


async def _grade(model):
    return await evaluate_answer_with_llm(
        question_text="分别解释原因和应对办法。",
        answer_text="我先说明原因。",
        followups=[dict(question="如何处理？", answer="我不知道。")],
        rubric=[dict(point="原因", weight=7), dict(point="处理", weight=3)],
        llm_provider=model,
    )


@pytest.mark.parametrize("bad", [70, "完整", ["全"], ["全", "无", "半"], ["全", 0], ["错", "对"]])
async def test_invalid_marks_cannot_bypass_model_contract_or_retry(bad):
    model = _model(bad)
    with pytest.raises(ValueError):
        await _grade(model)
    assert len(model.requests) == 1


async def test_decline_stops_followups_without_erasing_earlier_credit():
    model = _model(["全", "无"])
    grade = await _grade(model)
    assert grade.score == 70
    assert "最多还能追问0次" in model.requests[0][0]["content"]
    assert "我先说明原因" in model.requests[0][1]["content"]
    schema = json.loads(model.requests[0][0]["content"].split("JSON schema:\n")[-1])
    marks = schema["properties"]["score"]
    assert marks["minItems"] == marks["maxItems"] == 2


@pytest.mark.parametrize(
    ("replies", "merge"),
    [
        ([], False),
        (["我不知道。"], False),
        (["我会这样修正。"], True),
        (["我会这样修正。", "这里再加一个限制。"], False),
    ],
)
async def test_only_first_substantive_reply_gets_a_second_chance(replies, merge):
    model = _model("仅分析")
    await evaluate_answer_with_llm(
        question_text="你会怎么解决？",
        answer_text="我先说明原因。",
        followups=[{"question": "怎么处理？", "answer": reply} for reply in replies],
        llm_provider=model,
    )
    system, data = model.requests[0]
    assert ("第一次补答后的决定" in system["content"]) == merge
    assert "我先说明原因" in data["content"]
    for reply in replies:
        assert reply in data["content"] and reply not in system["content"]
