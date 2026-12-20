from html import escape

from scripts.interview_bench.metrics import summarize
from scripts.interview_bench.report import render


def _row(**changes):
    return (
        dict(
            key="redis/giveup",
            run=1,
            role="后端开发",
            question="说明缓存故障",
            answer="不会",
            min_score=0,
            max_score=15,
            expect_followup=False,
            reason="未作答",
            score=0,
            followups=[],
            replies=[],
            strengths=[],
            quotes=[],
            improvements=[],
            issues=[],
            error=None,
            latencies_ms=[1201],
            calls=[{"total_tokens": 1051}],
        )
        | changes
    )


def _report(*rows):
    return dict(
        suite_hash="suite1",
        revision="v1",
        created_at="2026-01-02",
        model="deepseek-flash",
        mode="voice",
        repeat=max(row["run"] for row in rows),
        rows=rows,
        summary=summarize(rows, 0, 0, 0),
    )


def test_standalone_report_escapes_untrusted_text_and_omits_raw_requests():
    payload = '</p><img src="https://example.org"><script>alert(1)</script>'
    row = _row(
        answer=payload,
        quotes=[payload],
        strengths=[payload],
        improvements=[payload],
        followups=[payload],
        replies=[payload],
        calls=[{"total_tokens": 1051, "headers": "secret"}],
    )
    page = render(_report(row))
    assert page.count(escape(payload)) == 6
    assert "<img" not in page and "<script" not in page and "secret" not in page
    assert "1,051 tokens" in page and "1.201 s" in page
    assert "0/0" in page and "语音评分" in page
    assert "<strong>0</strong>" in page and 'id="new"' not in page


def test_differences_match_by_key_and_repetition_including_new_issues_on_failing_cases():
    current = _report(
        _row(score=30, issues=["越界", "追问错误"]),
        _row(run=2),
        _row(key="sql/giveup", score=None, calls=[{}], issues=["未取得终分"], error="Timeout"),
    )
    baseline = _report(
        _row(run=2, score=25, issues=["越界"]),
        _row(key="sql/giveup"),
        _row(score=20, issues=["越界"]),
    )
    page = render(current, baseline)
    assert 'class="review new"' in page and 'class="error new"' in page
    assert "新增问题 2" in page and "已恢复" in page and "待复核 2" in page
    assert "基线 · 20 分" in page.split("</details>")[0]
    assert "另有 1 次缺少用量" in page and "Timeout" in page
    assert "<strong>—</strong>" in page


def test_timings_split_individual_calls_and_keep_followups_before_a_failure():
    current = _report(
        _row(
            followups=["为什么？", "如何验证？"],
            replies=["原因", "验证"],
            latencies_ms=[100, 300, 1001],
            calls=[{"completion_tokens": 0}, {}, {"completion_tokens": 100}],
        ),
        _row(
            run=2,
            score=None,
            error="InvalidGrade",
            followups=["补充一下？"],
            replies=["补充"],
            latencies_ms=[200, 9000],
            calls=[{"completion_tokens": 41}, {"completion_tokens": 2}],
        ),
        _row(run=3, issues=["分数待复核"], latencies_ms=[1501]),
    )
    baseline = _report(_row(), _row(run=2), _row(run=3))
    page = render(current, baseline)
    new, old = page.split("<caption>基线</caption>")
    assert "<caption>本次</caption>" in new
    assert "追问</th><td>3</td><td>0.200 s</td><td>0.300 s</td><td>20.5 (2)</td>" in new
    assert "终评</th><td>2</td><td>1.251 s</td><td>1.501 s</td><td>100.0 (1)</td>" in new
    assert "失败</th><td>1</td><td>9.000 s</td><td>9.000 s</td><td>2.0 (1)</td>" in new
    assert "终评</th><td>3</td><td>1.201 s</td><td>1.201 s</td><td>—</td>" in old
    assert "失败</th><td>0</td><td>—</td><td>—</td><td>—</td>" in old


def test_timings_skip_unaligned_recordings_and_never_infer_output_from_totals():
    current = _report(
        _row(score=None, error="NotRun", latencies_ms=[], calls=[]),
        _row(run=2, latencies_ms=[], calls=[]),
        _row(run=3, calls=[]),
        _row(run=4, followups=["旧追问"], replies=["旧补充"]),
        _row(run=5, calls=[{"total_tokens": 123, "completion_tokens": "<script>bad</script>"}]),
    )
    page = render(current)
    assert "3 份样本记录不完整" in page
    assert "追问</th><td>0</td>" in page and "失败</th><td>0</td>" in page
    assert "终评</th><td>1</td><td>1.201 s</td><td>1.201 s</td><td>—</td>" in page
    assert "<script>" not in page and "基线" not in page


def test_timing_percentiles_match_summary_for_twenty_calls():
    report = _report(*(_row(key=f"sql/{i}", latencies_ms=[100 * i]) for i in range(20, 0, -1)))
    assert report["summary"]["p50_ms"] == 1050 and report["summary"]["p95_ms"] == 1900
    assert "终评</th><td>20</td><td>1.050 s</td><td>1.900 s</td>" in render(report)
