import json

import httpx
import pytest

from app.core.config import get_settings
from app.providers.llm import MockLLMProvider, create_llm_provider
from scripts.interview_bench.grading import Observation, grade, review
from scripts.interview_bench.live import Calls, _run, run_live
from scripts.interview_bench.metrics import (
    check_repeatability,
    compare_answers,
    compare_runs,
    summarize,
)
from scripts.interview_bench.suite import load_suite


def result(score, ask=None, **fields):
    return json.dumps(
        dict(
            score=score,
            needs_followup=bool(ask),
            followup_question=ask,
            strengths=[],
            improvements=["说明具体措施。"],
        )
        | fields
    )


async def test_only_final_score_and_answer_evidence_count_after_followup():
    group = load_suite(("controls",))[0]
    case = group.cases[-1]
    model = MockLLMProvider(
        [
            result("零散", "如何排除未付款订单？"),
            result("完整", strengths=["正确过滤"], strength_quotes=["排除所有未付款的订单"]),
        ]
    )
    obs = await grade(model, group, case)
    assert not obs.error and not obs.issues
    assert obs.score == 90 and obs.replies == [case.reply]
    assert len(obs.latencies_ms) == 2
    # The assessor must never see the label, expected range or scripted future reply.
    first = model.requests[0][-1]["content"]
    assert not any(v in first for v in [case.reason, case.reply, "min_score", "equivalent_to"])
    assert case.reply in model.requests[1][-1]["content"]


async def test_turn_prompt_separates_finding_from_score_and_specifies_feedback_shapes():
    from typing import get_args

    from app.services.interview_engine.turn_policy import Finding

    group = load_suite(("controls",))[0]
    model = MockLLMProvider([result("完整", finding="一致")])
    obs = await grade(model, group, group.cases[0])
    assert obs.score == 90
    prompt = model.requests[0][0]["content"].split("JSON schema:")[0]
    assert "finding 仅选「" + "、".join(get_args(Finding)) + "」" in prompt
    assert "assessed_requirement 用一个字符串" in prompt
    assert "improvements 是字符串数组" in prompt


async def test_formula_hint_is_rejected_live_and_flagged_when_replaying_prior_runs():
    group = load_suite(("backend",))[0]
    case = group.cases[2]
    hint = "平均耗时应为总耗时除以请求数，能重新算一次吗？"
    model = MockLLMProvider([result("零散", hint)])
    obs = await grade(model, group, case)
    assert obs.error == "RejectedFollowup"
    assert obs.score is None and not obs.followups and len(model.requests) == 1

    prior = Observation(score=45, followups=[hint], replies=["我不知道。"])
    review(prior, case, group)
    assert "追问包含答案提示" in prior.issues


async def test_absent_target_and_invented_quote_are_detected():
    group = load_suite(("backend",))[0]
    model = MockLLMProvider(
        [
            result("颠倒", "能解释一下上面的结论吗？"),
            result("主干错误", strengths=["准确"], strength_quotes=["不是我的话"], improvements=[]),
        ]
    )
    obs = await grade(model, group, group.cases[2])
    assert obs.score == 55
    assert obs.replies == ["我不知道。"]
    assert len(obs.issues) == 3
    assert any("关键词" in s for s in obs.issues)


async def test_all_claims_are_checked_before_the_report_display_limit():
    group = load_suite(("controls",))[0]
    case = group.cases[3]
    pairs = [
        {"quote": "只保留已付款订单", "comment": "正确过滤"},
        {"quote": "COUNT(DISTINCT buyer_id)", "comment": "统计独立买家"},
        {"quote": "同一人下多单也只计一次", "comment": "解释去重"},
    ]
    payload = json.loads(result("完整"))
    del payload["strengths"]
    payload["evidence"] = pairs
    good = json.dumps(payload)
    pairs[2]["quote"] = "编造的第三条"
    model = MockLLMProvider([good, json.dumps(payload)])
    assert not (await grade(model, group, case)).issues
    assert (await grade(model, group, case)).issues == ["优点或引文未通过原话校验"]


@pytest.mark.parametrize("bad", ["oops", result("完整", "重复追问？"), result(101), result(90)])
async def test_invalid_grades_never_pass_or_use_local_fallback(bad):
    group = load_suite(("backend",))[0]
    model = MockLLMProvider([result("完整", "重复追问？"), bad])
    obs = await grade(model, group, group.cases[-1])
    assert obs.score is None and obs.error and obs.issues
    assert len(model.requests) == 2


@pytest.mark.parametrize(
    ("index", "bad", "code"),
    [
        (0, "not-json-private", "InvalidJSON"),
        (0, result("private"), "InvalidGrade"),
        (0, result("零散", **{"private": "secret"}), "InvalidFeedback"),
        (0, result("零散", finding="private"), "InvalidFinding"),
        (0, result("零散", assessed_requirement=["secret"]), "InvalidRequirement"),
        (0, result("零散", improvements="private"), "InvalidImprovements"),
        (0, result("零散", review_hint=["secret"]), "InvalidReviewHint"),
        (0, result("零散", evidence=[{"private": "secret"}]), "InvalidEvidence"),
        (1, result(["全"]), "RubricLengthMismatch"),
        (1, result(["无"] * 7), "RubricLengthMismatch"),
        (1, result(["全"] * 5 + ["private"]), "InvalidGrade"),
    ],
)
async def test_diagnostics_distinguish_invalid_marks_without_returning_model_data(index, bad, code):
    group = load_suite(("backend",))[index]
    obs = await grade(MockLLMProvider([bad]), group, group.cases[0])
    assert obs.error == code and obs.score is None and len(obs.latencies_ms) == 1
    assert "secret" not in obs.model_dump_json() and "private" not in obs.model_dump_json()


async def test_rubric_sent_but_metadata_and_headers_excluded_from_telemetry(monkeypatch):
    group = load_suite(("backend",))[1]
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_provider", "openai_compatible")
    monkeypatch.setattr(settings, "llm_base_url", "https://api.deepseek.com")
    monkeypatch.setattr(settings, "llm_model_fast", "deepseek-flash")
    monkeypatch.setattr(settings, "llm_api_key", type(settings.llm_api_key)("test-secret"))
    calls = Calls()

    def receive(request):
        body = json.loads(request.content)
        assert body["thinking"]["type"] == "disabled"
        candidate = body["messages"][-1]["content"]
        assert group.rubric[0].point in candidate and group.cases[0].reason not in candidate
        if len(calls.items) > 1:
            return httpx.Response(503, text="test-secret")
        return httpx.Response(
            200,
            json={
                "usage": {"total_tokens": 300, "invalid_token_field": "test-secret"},
                "choices": [
                    {
                        "message": {
                            "content": result(["无"] * len(group.rubric)),
                            "reasoning_content": "test-secret",
                        }
                    }
                ],
            },
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(receive),
        event_hooks={"request": [calls.sent], "response": [calls.received]},
    ) as client:
        provider = create_llm_provider(settings, http_client=client).for_live_turn()
        valid = await grade(provider, group, group.cases[0])
        invalid = await grade(provider, group, group.cases[0])
    assert not valid.issues
    assert invalid.error == "HTTP 503" and invalid.score is None
    assert calls.items == [{"status": 200, "total_tokens": 300}, {"status": 503}]


async def test_live_does_not_accept_mock(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_provider", "mock")
    with pytest.raises(ValueError, match="live benchmark"):
        await run_live(load_suite(), "voice", 1)


async def test_interrupted_run_keeps_completed_samples(tmp_path, monkeypatch):
    from scripts.interview_bench.grading import Observation

    calls = Calls(tmp_path / "partial.jsonl")

    async def cancelled(provider, group, case):
        if case.id != "giveup":
            raise InterruptedError()
        calls.items.append({"total_tokens": 120})
        return Observation(score=0)

    monkeypatch.setattr("scripts.interview_bench.live.grade", cancelled)
    with pytest.raises(InterruptedError):
        await _run(load_suite(("backend",)), 1, None, calls)
    kept = json.loads(calls.journal.read_text(encoding="utf8"))
    assert kept["calls"] == [{"total_tokens": 120}] and kept["key"] == "redis/giveup"


async def test_unrelated_followup_cannot_trigger_the_scripted_repair():
    group = load_suite(("controls",))[0]
    model = MockLLMProvider([result("仅分析", "你对前端有兴趣吗？"), result("仅分析")])
    obs = await grade(model, group, group.cases[-1])
    assert obs.replies == ["我不知道。"]
    assert any("关键词" in s for s in obs.issues)


@pytest.mark.parametrize("status", [401, 402, 403, 429])
async def test_halt_keeps_prior_usage_and_skips_remaining_requests(monkeypatch, status):
    calls = Calls()

    async def record(provider, group, case):
        from scripts.interview_bench.grading import Observation

        if case.id == "giveup":
            calls.items.append({"total_tokens": 123})
            return Observation(score=0)
        assert case.id == "wrong"
        calls.items.append({"status": status})
        return Observation(error=f"HTTP {status}", issues=["未取得有效终分"])

    monkeypatch.setattr("scripts.interview_bench.live.grade", record)
    rows, ordered, pairs = await _run(load_suite(("backend",)), 2, None, calls)
    assert len(rows) == 24 and rows[1]["error"] == f"HTTP {status}"
    assert all(r["error"] == "NotRun" and not r["calls"] for r in rows[2:])
    stats = summarize(rows, ordered, pairs, 0)
    assert stats["calls"] == 2 and stats["tokens"] == 123 and stats["missing_usage"] == 1
    assert stats["passed"] == 1 and stats["errors"] == 23 and pairs == 20


def test_ties_fail_even_in_range_and_errors_remain_in_denominators():
    group = load_suite(("backend",))[0]
    rows = [
        dict(
            key=case.id,
            score=score,
            error="TimeoutError" if score is None else None,
            min_score=case.min_score,
            max_score=case.max_score,
            expect_followup=case.followup,
            issues=[],
            followups=["?"] * int(case.followup),
            latencies_ms=[100],
            calls=[{}],
        )
        for case, score in zip(group.cases, [0, 10, None, 70, 90, 90], strict=True)
    ]
    ordered, pairs = compare_answers(group, rows)
    # Only 0→10 and 70→90 are strictly ordered. The missing grade breaks two pairs.
    assert (ordered, pairs) == (2, 5)
    assert rows[-1]["issues"]
    summary = summarize(rows, ordered, pairs, 0)
    assert summary["in_band"] == 5 and summary["errors"] == 1
    assert summary["passed"] == 4 and summary["total"] == 6
    assert summary["missing_usage"] == 6


def test_equivalent_answers_and_repeated_runs():
    group = load_suite(("controls",))[0]
    rows = [dict(score=score, issues=[]) for score in [0, 0, 10, 80, 90, 85]]
    assert compare_answers(group, rows) == (0, 0)
    assert rows[-2]["issues"] and not rows[-1]["issues"]
    samples = [dict(key="x", score=s, followups=[], issues=[], error=None) for s in (80, 85, 86)]
    assert check_repeatability(samples) == 1 and all(r["issues"] for r in samples)


def test_compare_incompatible_input_or_regressions():
    row = dict(key="g/c", run=1, issues=[])
    base = dict(version=1, suite_hash="abc", mode="voice", repeat=1, rows=[row])
    current = base | dict(rows=[row | dict(issues=["missing"])])
    assert compare_runs(current, base) == ["g/c#1"]
    for change in [
        dict(mode="text"),
        dict(suite_hash="wrong"),
        dict(rows=[]),
        dict(rows=[row, row]),
    ]:
        with pytest.raises(ValueError):
            compare_runs(current, base | change)
