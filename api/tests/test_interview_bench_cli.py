import json

import pytest

from scripts.interview_bench import __main__ as cli
from scripts.interview_bench.grading import Observation
from scripts.interview_bench.metrics import summarize
from scripts.interview_bench.suite import fingerprint, load_suite


def test_no_implicit_requests_even_when_a_key_exists(monkeypatch, tmp_path):
    def unexpected(*args):
        raise AssertionError("unexpected paid call")

    monkeypatch.setattr(cli, "run_live", unexpected)
    assert cli.main([]) == 0
    wrong = tmp_path / "b.json"
    wrong.write_text(json.dumps(dict(version=1, suite_hash="other", rows=[{}])))
    assert cli.main(["--live", "--baseline", str(wrong), "--out", str(tmp_path / "bad")]) == 2
    assert cli.main(["--live", "--out", str(tmp_path)]) == 2


def _recording():
    groups = load_suite(("transfer",))
    rows = []
    for g in groups:
        for c in g.cases:
            obs = Observation(score=(c.min_score + c.max_score) // 2)
            if c.targets:
                obs.followups = [c.targets[0] + "？"]
                obs.replies = ["我不知道。"]
            if obs.score >= 75:
                obs.strengths = ["说明依据"]
                obs.quotes = [c.answer[:16]]
            else:
                obs.improvements = ["核对题意"]
            rows.append(obs.row(g, c, 1))
    return dict(
        version=1,
        suite_hash=fingerprint(groups),
        revision="a",
        created_at="now",
        model="test",
        mode="text",
        repeat=1,
        summary=summarize(rows, 10, 10, 0),
        rows=rows,
    )


def test_replay_reports_new_issues_without_network_or_overwriting(tmp_path, monkeypatch):
    report = _recording()
    rows = report["rows"]
    baseline = tmp_path / "base.json"
    baseline.write_text(json.dumps(report))
    rows[0]["improvements"] = []
    rows[0]["issues"] = ["低分缺少模型改进建议"]
    report["summary"] = summarize(rows, 10, 10, 0)

    async def recorded(*args):
        return report

    monkeypatch.setattr(cli, "run_live", recorded)
    out = tmp_path / "a"
    assert (
        cli.main(["--live", "--suite", "transfer", "--baseline", str(baseline), "--out", str(out)])
        == 1
    )
    assert "新增问题 1" in (out / "report.html").read_text(encoding="utf-8")
    replay = ["--replay", str(out / "report.json"), "--out"]
    assert cli.main([*replay, str(tmp_path / "b")]) == 0
    assert cli.main([*replay, str(tmp_path / "c"), "--strict"]) == 1
    assert cli.main([*replay, str(out)]) == 2


@pytest.mark.parametrize("damage", ["summary", "excerpt", "duplicate", "missing", "status"])
def test_refuse_corrupt_baseline_before_model_call(tmp_path, monkeypatch, damage):
    def unexpected(*args):
        raise AssertionError("unexpected paid call")

    monkeypatch.setattr(cli, "run_live", unexpected)
    report = _recording()
    if damage == "summary":
        report["summary"]["passed"] = 0
    if damage == "excerpt":
        report["rows"][0]["answer"] = "改写"
    if damage == "duplicate":
        report["rows"].append(report["rows"][0])
    if damage == "missing":
        del report["rows"][0]["quotes"]
    if damage == "status":
        report["rows"][0]["score"] = None
    fixture = tmp_path / "recorded.json"
    fixture.write_text(json.dumps(report))
    args = [
        "--live",
        "--suite",
        "transfer",
        "--baseline",
        str(fixture),
        "--out",
        str(tmp_path / "out"),
    ]
    assert cli.main(args) == 2


def test_strict_replay_recomputes_checks_instead_of_trusting_stale_flags(tmp_path):
    report = _recording()
    report["rows"][-1]["quotes"] = ["不存在的引文"]
    fixture = tmp_path / "stale.json"
    fixture.write_text(json.dumps(report))
    out = tmp_path / "new"
    assert cli.main(["--strict", "--replay", str(fixture), "--out", str(out)]) == 1
    saved = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert saved["summary"]["passed"] == 11
    assert saved["rows"][-1]["issues"] == ["优点或引文未通过原话校验", "高分缺少有效引文"]
