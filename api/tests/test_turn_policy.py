"""Single-call decisions: a contradiction cannot pass as a complete answer."""

import json

import httpx
import pytest

from app.core.config import get_settings
from app.providers.llm import MockLLMProvider, OpenAICompatibleProvider
from app.services.interview_engine.evaluation import evaluate_answer_with_llm

QUESTION = "本次调度有 A、B 两个备选方案，分别核算成本后如何选择？"
ORIGINAL = "我按单位成本估算了方案 A。"


async def grade(
    *answers,
    score="完整",
    finding="矛盾",
    missing="最终成本",
    question=None,
    rubric=None,
    previous="再说一些细节？",
):
    payload = dict(
        score=score,
        finding=finding,
        missing_point=missing,
        needs_followup=bool(question),
        followup_question=question,
        evidence=[],
        improvements=[],
        review_hint=None,
    )
    if rubric:
        payload.pop("finding")
    model = MockLLMProvider([json.dumps(payload)])
    result = await evaluate_answer_with_llm(
        question_text=QUESTION,
        answer_text=ORIGINAL,
        followups=[{"question": previous, "answer": answer} for answer in answers],
        rubric=rubric,
        llm_provider=model,
    )
    assert len(model.requests) == 1
    return result


@pytest.mark.parametrize("score", ["含糊", "完整", "深入", "主干错误"])
async def test_one_more_check_for_partial_conflict(score):
    secret = "只提供正确结果 3750 元"
    result = await grade("根据数量，我计算的总成本是 250 元。", score=score, missing=secret)
    assert result.score == 55 and result.needs_followup
    assert result.followup_question and "3750" not in result.followup_question
    assert "再说一些细节" in result.followup_question
    assert (
        result.next_question([QUESTION, "再说一些细节？"], "估算为250元")
        == result.followup_question
    )
    assert not result.improvements and not result.evidence


@pytest.mark.parametrize(
    "answers", [("我不知道。",), ("跳过本题",), (ORIGINAL,), ("我漏算了。", "不改答案。")]
)
async def test_contradiction_after_stop_is_not_high_credit(answers):
    result = await grade(*answers)
    assert not result.needs_followup and not result.followup_question
    assert result.score == 55 and result.improvements


async def test_incomplete_clarification_keeps_public_context_without_revealing_solution():
    previous = "如何比较两个方案的总成本？"
    answer = "我只核算了方案 A 的单价。"
    result = await grade(
        answer, score="可行但漏项", finding="缺项", missing="方案 B 为 3750 元", previous=previous
    )
    question = result.next_question([QUESTION, previous], answer)
    assert question and previous[:-1] in question and question != previous
    assert "3750" not in question and not result.improvements and not result.evidence


@pytest.mark.parametrize("previous", ["不应重复。" * 12, "先算什么？再选哪个？", "成本\n明细"])
async def test_repair_does_not_quote_long_or_multi_part_prompts(previous):
    result = await grade("先看单价。", finding="缺项", previous=previous)
    assert result.needs_followup and previous[:3] not in result.followup_question


async def test_analysis_is_not_a_decision():
    result = await grade("不补充了", score="可行但漏项", finding="仅现状")
    assert result.score == 45 and not result.needs_followup


@pytest.mark.parametrize("missing", [None, "无", "无缺项", ""])
async def test_no_new_requirement_after_a_correction(missing):
    result = await grade("B 方案成本更低，我改选 B。", finding="一致", missing=missing)
    assert result.score == 90 and not result.needs_followup


@pytest.mark.parametrize("score", ["无关", "颠倒", "零散"])
async def test_missing_information_alone_does_not_force_followup(score):
    result = await grade(score=score, finding="缺项")
    assert not result.needs_followup and result.score <= 30


async def test_fully_incorrect_rubric_cannot_ask_another_question():
    result = await grade(
        score=["无", "无"],
        question="怎么改进？",
        rubric=[{"point": "成本", "weight": 40}, {"point": "选择", "weight": 60}],
    )
    assert result.score == 0 and not result.needs_followup and not result.followup_question
    assert result.improvements


async def test_weighted_result_never_replaced_by_open_band():
    result = await grade(
        "我不补充了。",
        score=["全", "半"],
        rubric=[{"point": "成本", "weight": 40}, {"point": "选择", "weight": 60}],
    )
    assert result.score == 70 and not result.needs_followup


@pytest.mark.parametrize("effort", [None, "high"])
async def test_verification_is_scoped_to_the_current_structured_request(monkeypatch, effort):
    sent = []

    async def send(request):
        sent.append(json.loads(request.content))
        turn = dict(
            score="完整",
            finding="一致",
            needs_followup=False,
            followup_question=None,
            evidence=[],
            improvements=[],
        )
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(turn)}}]})

    monkeypatch.setattr(get_settings(), "llm_model_fast", "deepseek-flash")
    async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as http:
        llm = OpenAICompatibleProvider(
            api_key="test",
            default_model="deepseek-flash",
            base_url="https://api.deepseek.com",
            reasoning_effort=effort,
            http_client=http,
        ).for_live_turn()
        for question in ["这次如何改进？", "开始时有30件货，卖出8件后剩余多少件？", "怎么验证？"]:
            await evaluate_answer_with_llm(
                question_text=question, answer_text="先核对订单再看记录。", llm_provider=llm
            )
    assert len(sent) == 3 and sent[0].get("thinking") == sent[-1].get("thinking")
    assert sent[1].get("reasoning_effort") == (effort or "low")
    if effort:
        assert all(p.get("reasoning_effort") == effort for p in sent)
    else:
        assert sent[0]["thinking"] == {"type": "disabled"}


@pytest.mark.parametrize(
    "detail", ["附加分。补充验证方案", "加分项：考虑异常回滚", "附加项 仅供拓展"]
)
async def test_extra_credit_is_not_a_followup_requirement(detail):
    rubric = [{"point": "方案", "weight": 85}, {"point": "补充", "weight": 15, "detail": detail}]
    result = await grade(score=["全", "无"], question="还有哪些异常？", rubric=rubric)
    assert result.score == 85 and not result.needs_followup and not result.followup_question


async def test_missing_required_criterion_still_gets_a_followup():
    rubric = [
        {"point": "方案", "weight": 85},
        {"point": "补充", "weight": 15, "detail": "验证是必答，额外验证是附加分"},
    ]
    result = await grade(score=["全", "无"], question="如何验证？", rubric=rubric)
    assert result.score == 85 and result.needs_followup


@pytest.mark.parametrize("decline", [True, False])
async def test_skipping_a_calculation_does_not_suggest_an_unverified_result(decline):
    advice = "补充退货后实际库存为38件。"
    hint = "最后剩余38件。"
    model = MockLLMProvider(
        [
            json.dumps(
                dict(
                    score="可行但漏项",
                    finding="缺项",
                    missing_point="最终库存",
                    needs_followup=False,
                    followup_question=None,
                    evidence=[],
                    improvements=[advice],
                    review_hint=hint,
                )
            )
        ]
    )
    result = await evaluate_answer_with_llm(
        question_text="原有36件，出库8件，退货2件。先计算发货后库存，再计算退货后库存。",
        answer_text="发货后还有28件。",
        followups=[
            {"question": "之后呢？", "answer": "请跳过" if decline else "再减2件。"},
            *([] if decline else [{"question": "复核一下？", "answer": "我选择减。"}]),
        ],
        llm_provider=model,
    )
    assert result.score == 70 and not result.needs_followup
    if decline:
        assert result.improvements and "38" not in result.improvements[0]
        assert result.review_hint is None
    else:
        assert result.improvements == [advice] and result.review_hint == hint


@pytest.mark.parametrize(
    ("question", "first", "later"),
    [
        ("原有30件，出库5件后数量是多少？", True, True),
        ("依次执行两次写入和一次撤销，请说明变化。", False, True),
        ("谈谈你对 Python 3 的理解。", False, False),
        ("解释 HTTP 403 和 401 的区别。", False, False),
        ("1000ms 定时器和布局计算为什么越调越多？如何清理这两项资源？", False, False),
        ("计算机有 8 个核心与 16 GB 内存，请解释调度策略。", False, False),
        ("单价 50 元，订了 3 件。请计算总价。", True, True),
        ("核算 2 件商品打 8 折后的成本。", True, True),
    ],
)
def test_selective_reasoning(question, first, later):
    from app.services.interview_engine.turn_policy import needs_verification

    assert needs_verification(question, followup=False) is first
    assert needs_verification(question, followup=True) is later
