import json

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


def test_replay_reports_new_issues_without_network_or_overwriting(tmp_path, monkeypatch):
    groups = load_suite(("transfer",))
    rows = [Observation(score=c.min_score).row(g, c, 1) for g in groups for c in g.cases]
    baseline = tmp_path / "base.json"
    report = dict(
        version=1,
        suite_hash=fingerprint(groups),
        revision="a",
        created_at="now",
        model="test",
        mode="text",
        repeat=1,
        summary=summarize(rows, 0, 0, 0),
        rows=rows,
    )
    baseline.write_text(json.dumps(report))
    rows[0]["issues"] = ["终分超出预期区间"]
    report["summary"] = summarize(rows, 0, 0, 0)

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
