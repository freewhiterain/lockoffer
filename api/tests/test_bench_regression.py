import json
import socket
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.interview_bench.grading import Observation
from scripts.interview_bench.metrics import summarize
from scripts.interview_bench.regression import main
from scripts.interview_bench.suite import fingerprint, load_suite

PRIVATE = "private-observation"


@pytest.fixture
def recording():
    groups = load_suite(("transfer",))
    rows = []
    for group in groups:
        for case in group.cases:
            obs = Observation(score=(case.min_score + case.max_score) // 2, review_hint=PRIVATE)
            if case.targets:
                obs.followups = [case.targets[0] + "？"]
                obs.replies = [PRIVATE]
            if obs.score >= 75:
                obs.quotes = [case.answer[:16]]
                obs.strengths = [PRIVATE]
            else:
                obs.improvements = [PRIVATE]
            rows.append(obs.row(group, case, 1))
    return dict(
        version=1,
        suite_hash=fingerprint(groups),
        revision=PRIVATE,
        created_at="now",
        model=PRIVATE,
        mode="voice",
        repeat=1,
        summary=summarize(rows, 10, 10, 0),
        rows=rows,
    )


def test_sorted_offline_discovery(tmp_path, recording, monkeypatch, capsys):
    def unexpected(*args):
        pytest.fail("unexpected network access")

    monkeypatch.setattr(socket.socket, "connect", unexpected)
    nested = tmp_path / "nested"
    nested.mkdir()
    original = json.dumps(recording).encode()
    names = ["new-transfer.json", "old-transfer.json", "trial-transfer.json", "nested/report.json"]
    for name in names:
        (tmp_path / name).write_bytes(original)
    (tmp_path / "metrics.json").write_bytes(original)
    (tmp_path / "partial.jsonl").write_bytes(original)
    (tmp_path / "log-transfer.json").write_text(json.dumps({"rows": [PRIVATE]}))
    assert main([str(tmp_path), "--strict"]) == 0
    output = capsys.readouterr().out
    assert [line.split('"')[1] for line in output.splitlines()[:-1]] == sorted(names)
    assert "4 valid, 0 invalid | passed 48/48 | errors 0" in output
    assert PRIVATE not in output and "frontend/giveup" not in output
    assert all((tmp_path / name).read_bytes() == original for name in names)


def test_recheck_stale_flags_and_report_only_failed_keys(tmp_path, recording, capsys):
    recording["rows"][0]["improvements"] = []
    (tmp_path / "report.json").write_text(json.dumps(recording))
    assert main([str(tmp_path)]) == 0
    assert main([str(tmp_path), "--strict"]) == 1
    output = capsys.readouterr().out
    assert "passed 11/12 | errors 0" in output and "review frontend/giveup#1" in output
    assert PRIVATE not in output and "frontend/wrong" not in output


def test_recorded_model_failure_is_valid_but_nonzero(tmp_path, recording, capsys):
    recording["rows"][0].update(score=None, error=PRIVATE)
    recording["summary"] = summarize(recording["rows"], 9, 10, 0)
    (tmp_path / "report.json").write_text(json.dumps(recording))
    assert main([str(tmp_path)]) == 1
    output = capsys.readouterr().out
    assert "1 valid, 0 invalid | passed 11/12 | errors 1" in output
    assert "errors frontend/giveup#1" in output and PRIVATE not in output


@pytest.mark.parametrize("field,value", [("ordered", 9), ("pairs", 11), ("unstable", 1)])
def test_cross_case_counters_are_recomputed(tmp_path, recording, capsys, field, value):
    recording["summary"][field] = value
    (tmp_path / "report.json").write_text(json.dumps(recording))
    assert main([str(tmp_path)]) == 2
    assert "invalid report" in capsys.readouterr().out


def test_reject_bad_reports_but_finish_batch_without_disclosing_inputs(tmp_path, recording, capsys):
    (tmp_path / "report.json").write_text(json.dumps({"model": PRIVATE}))
    (tmp_path / "partial-transfer.json").write_text(json.dumps({"suite_hash": PRIVATE}))
    (tmp_path / "old-transfer.json").write_text(json.dumps(recording | {"suite_hash": PRIVATE}))
    (tmp_path / "new-dialogue.json").write_text(json.dumps(recording))
    (tmp_path / "valid-transfer.json").write_text(json.dumps(recording))
    recording["rows"][0]["key"] = PRIVATE
    (tmp_path / "bad-transfer.json").write_text(json.dumps(recording))
    assert main([str(tmp_path)]) == 2
    output = capsys.readouterr().out
    assert '"old-transfer.json" | unknown suite revision' in output
    assert '"new-dialogue.json" | suite mismatch' in output
    assert '"report.json" | invalid report' in output
    assert '"bad-transfer.json" | invalid report' in output
    assert '"partial-transfer.json" | invalid report' in output
    assert "1 valid, 5 invalid" in output and PRIVATE not in output


def test_no_default_directory_no_empty_success_no_exception_text(tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit, match="2"):
        main([])
    assert main([str(tmp_path)]) == 2
    assert main([str(tmp_path / PRIVATE)]) == 2
    report = tmp_path / "report.json"
    report.touch()
    assert main([str(report)]) == 2

    def denied(path):
        raise PermissionError(PRIVATE)

    monkeypatch.setattr(Path, "read_bytes", denied)
    assert main([str(tmp_path)]) == 2
    output = capsys.readouterr().out
    assert "unreadable" in output and PRIVATE not in output


def test_skip_symlinks_and_windows_junctions(tmp_path, monkeypatch):
    # Creating a real symlink on Windows can require elevated permissions.
    (tmp_path / "report.json").touch()
    (tmp_path / "junction").mkdir()
    (tmp_path / "junction" / "report.json").touch()

    def lstat(path):
        assert path.parent == tmp_path, "entered junction"
        if path.name == "junction":
            return SimpleNamespace(
                st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT
            )
        return SimpleNamespace(st_mode=stat.S_IFLNK)

    monkeypatch.setattr(Path, "lstat", lstat)
    monkeypatch.setattr(Path, "read_bytes", lambda path: pytest.fail("followed link"))
    assert main([str(tmp_path)]) == 2
