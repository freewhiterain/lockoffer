"""Realtime defaults must never override an explicit model choice."""

import json

import httpx
import pytest

from app.core.config import Settings, get_settings
from app.models import InterviewTurn
from app.providers.llm import GRADING_TIMEOUT_SECONDS, OpenAICompatibleProvider, live_grading_client
from app.services.interview_engine.evaluation import (
    TurnEvalLLMResult,
    TurnGuidance,
    checked_followup,
    evaluate_answer_with_llm,
)
from app.services.interview_engine.sessions import _next_followup


@pytest.mark.parametrize("configured", [True, False])
async def test_default_live_pool_has_worker_lifetime_and_does_not_forward_cookies(configured):
    endpoint = "https://api.deepseek.com"
    config = Settings(
        _env_file=None,
        llm_provider="openai_compatible",
        llm_model_fast="deepseek-flash",
        llm_base_url=endpoint if configured else "https://vendor.example",
    )
    async with live_grading_client(config) as pool:
        if not configured:
            assert pool is None
            return
        assert pool and not pool.is_closed
        assert pool.timeout.read == GRADING_TIMEOUT_SECONDS
        assert pool.timeout.connect < GRADING_TIMEOUT_SECONDS
        pool.cookies.set("session", "first")
        req = pool.build_request("POST", endpoint + "/chat/completions")
        assert req.headers["Cookie"] == "session=first"
        for hook in pool.event_hooks["request"]:
            await hook(req)
        assert "Cookie" not in req.headers
        client = OpenAICompatibleProvider(
            api_key="test", base_url=endpoint, default_model="deepseek-flash"
        )
        async with client.for_live_turn(pool)._client() as http:
            assert http is pool
    assert pool.is_closed


@pytest.mark.parametrize(
    ("url", "model", "effort", "fast"),
    [
        ("https://api.deepseek.com", "deepseek-flash", None, True),
        ("https://api.deepseek.com/v1/", "deepseek-flash", None, True),
        ("https://api.deepseek.com", "deepseek-flash", "high", False),
        ("https://vendor.example", "deepseek-flash", None, False),
        ("https://api.deepseek.com", "other", None, False),
    ],
)
async def test_only_official_flash_live_structured_call_can_skip_thinking(url, model, effort, fast):
    requests = []

    async def capture(request):
        requests.append(json.loads(request.content))
        result = dict(
            needs_followup=False, followup_question=None, score=95, strengths=[], improvements=[]
        )
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(result)}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(capture)) as http:
        original = OpenAICompatibleProvider(
            api_key="test",
            default_model=model,
            base_url=url,
            http_client=http,
            reasoning_effort=effort,
        )
        live = original.for_live_turn()
        assert live.uses_live_flash(model) is fast
        assert not original.uses_live_flash(model)
        for provider in [live, original]:
            await provider.complete_structured([], response_model=TurnEvalLLMResult)
        await live.complete([])
    first, ordinary, other = requests
    assert "thinking" not in ordinary and "thinking" not in other
    assert first["model"] == model
    if fast:
        assert first["thinking"] == {"type": "disabled"} and "reasoning_effort" not in first
        assert ordinary["reasoning_effort"] == "low"
    else:
        assert first == ordinary
        if effort:
            assert first["reasoning_effort"] == effort


@pytest.mark.parametrize(
    ("options", "opening", "merge"),
    [
        ({}, True, False),
        ({"followups": [{"question": "验证什么？", "answer": "看延迟。"}]}, False, True),
        ({"followups": [{"question": "验证什么？", "answer": "我不知道。"}]}, False, False),
        ({"followups": [{"question": "验证什么？", "answer": "请直接换下一题。"}]}, False, False),
        (
            {
                "followups": [
                    {"question": "验证什么？", "answer": "看延迟。"},
                    {"question": "怎么比？", "answer": "看趋势。"},
                ]
            },
            False,
            False,
        ),
        ({"rubric": [{"point": "核对耗时", "weight": 1}]}, False, False),
        (
            {
                "rubric": [{"point": "核对耗时", "weight": 1}],
                "followups": [{"question": "验证什么？", "answer": "看延迟。"}],
            },
            False,
            False,
        ),
    ],
)
async def test_compact_voice_instruction_preserves_schema_and_verbatim_evidence(
    monkeypatch, options, opening, merge
):
    requests = []
    quote = "对比 SQL 耗时。"
    monkeypatch.setattr(get_settings(), "llm_model_fast", "deepseek-flash")

    async def capture(request):
        requests.append(json.loads(request.content)["messages"])
        result = dict(
            needs_followup=False,
            followup_question=None,
            score=["全"] if "rubric" in options else "完整",
            evidence=[dict(quote=quote, comment="核对耗时")],
            improvements=[],
        )
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(result)}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(capture)) as http:
        client = OpenAICompatibleProvider(
            api_key="test",
            default_model="deepseek-flash",
            base_url="https://api.deepseek.com",
            http_client=http,
        )
        for provider in (client.for_live_turn(), client):
            result = await evaluate_answer_with_llm(
                llm_provider=provider, question_text="如何验证？", answer_text=quote, **options
            )
            assert result.score == (100 if "rubric" in options else 90)
            assert result.strength_quotes == [quote]
    live, normal = requests
    assert "单行紧凑JSON" in live[0]["content"] and "单行紧凑JSON" not in normal[0]["content"]
    assert ("直接按颠倒档结算" in live[0]["content"]) is opening
    assert "直接按颠倒档结算" not in normal[0]["content"]
    assert ("逐项合并后只记候选人实际给出的结论" in live[0]["content"]) is merge
    assert ("放弃、跑题、重复、整体颠倒或已答全优先结算" in live[0]["content"]) is merge
    assert ("逐位比较" in live[0]["content"]) is merge
    assert "逐项合并后只记候选人实际给出的结论" not in normal[0]["content"]
    assert (
        live[0]["content"].split("JSON schema:")[-1]
        == normal[0]["content"].split("JSON schema:")[-1]
    )
    assert live[1] == normal[1] and quote in live[1]["content"]


@pytest.mark.parametrize(
    ("text", "hint", "expected"),
    [
        ("这道题我不会，下一题。", "你会如何衡量上线效果？", None),
        ("先查日志。", "你是如何定位慢查询的?", None),
        ("不确定。", "参考答案：使用唯一约束。", None),
        ("先排查。", "你检查了哪些指标？遇到过什么困难？", "你检查了哪些指标？"),
    ],
)
def test_local_hints_obey_the_same_boundaries_as_live_questions(text, hint, expected):
    turn = InterviewTurn(question_text="你是如何定位慢查询的？", followups_json=[])
    guidance = TurnGuidance([], [hint], None)
    assert _next_followup(turn, text, 0, None, guidance) == expected


@pytest.mark.parametrize(
    "reply",
    [
        "下一题。",
        "请跳过这道题吧。",
        "请跳过本题。",
        "跳过本次追问吧。",
        "我不想回答本题了。",
        "我不想继续答这题了，换下一题吧。",
        "剩下这项我不补充了，请直接下一题。",
        "余下那一栏我就不答了，咱们换下一题吧。",
        "剩下这位我不做判断了，请问下一题。",
        "这道题我确实不会，请跳过。",
        "我没有补充了。",
        "请跳过这个追问。",
        "这道题没什么要补充的了，下一题吧。",
        "我没别的要补充了。",
        "这个追问我先跳过。",
        "不再补充了。",
    ],
)
def test_explicit_end_overrides_a_proposed_followup(reply):
    assert checked_followup("如何验证？", ["你会怎么解决？"], reply) is None


@pytest.mark.parametrize(
    "reply",
    [
        "请跳过本题中的空行。",
        "我不会跳过校验。",
        "跳过空行，进入下一题。",
        "暂时不清楚，但能先看日志。",
        "不要换下一题。",
        "我没有补充了，但数据库用了唯一索引。",
        "这个追问我先跳过校验步骤，讲一下缓存。",
        "请跳过这个追问中的示例数据。",
    ],
)
def test_discussing_a_skip_is_not_a_request_to_end(reply):
    assert checked_followup("如何验证？", ["你会怎么解决？"], reply) == "如何验证？"


@pytest.mark.parametrize("prelude", ["请问，", "再请问，", "我想问一下，", "那请问", "请问一下"])
def test_politeness_is_not_a_new_question(prelude):
    question = "如何验证写入成功？"
    assert checked_followup(prelude + question, [question], "我看过日志。") is None
    new = prelude + "如何验证写入失败？"
    assert checked_followup(new, [question], "我看过日志。") == new


def test_grading_instruction_names_the_same_bands_as_the_schema():
    from typing import get_args

    from app.services.interview_engine.assessment import Band, score_instruction

    allowed = "、".join(get_args(Band))
    assert allowed in score_instruction(0)
    assert allowed in score_instruction(0, "initial_score 和 retry_score 各自")
    assert allowed not in score_instruction(3)
