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
