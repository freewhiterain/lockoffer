"""Recheck report.json and *-<suite>.json recursively, offline and read-only."""

import argparse
import json
import stat
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

from scripts.interview_bench.replay import read_report
from scripts.interview_bench.suite import SETS, fingerprint, load_suite


def _candidates(directory: Path) -> Iterator[tuple[Path, str | None]]:
    for path in sorted(directory.iterdir()):
        info = path.lstat()
        # Skip Windows junctions too. lstat excludes POSIX links from both tests below.
        if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            continue
        if stat.S_ISDIR(info.st_mode):
            yield from _candidates(path)
        elif stat.S_ISREG(info.st_mode) and path.suffix == ".json":
            prefix, _, suite = path.stem.rpartition("-")
            if path.name == "report.json":
                yield path, None
            elif prefix and suite in SETS:
                yield path, suite


def _read(path: Path, suite: str | None) -> dict | None:
    if suite:
        # Experiment dumps share their directories with unrelated logs and metrics.
        data = json.loads(path.read_bytes())
        if not isinstance(data, dict) or "suite_hash" not in data:
            return None
    report = read_report(path)
    if suite and report["suite_hash"] != fingerprint(load_suite(SETS[suite])):
        raise ValueError("suite mismatch")
    return report


def _show(name: str, report: dict) -> None:
    stats = report["summary"]
    print(f"{name} | passed {stats['passed']}/{stats['total']} | errors {stats['errors']}")
    errors, review = [], []
    for row in report["rows"]:
        key = f"{row['key']}#{row['run']}"
        if row["error"]:
            errors.append(key)
        elif row["issues"]:
            review.append(key)
    if errors:
        print("  errors", ", ".join(errors))
    if review:
        print("  review", ", ".join(review))


def _batch(directory: Path, strict: bool) -> int:
    totals = Counter()
    valid = invalid = 0
    for path, suite in _candidates(directory):
        name = json.dumps(path.relative_to(directory).as_posix())
        try:
            report = _read(path, suite)
        except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError) as exc:
            # Validation errors may contain raw observations or uncontrolled keys.
            reason = "unreadable" if isinstance(exc, OSError) else "invalid report"
            if exc.args in (("unknown suite revision",), ("suite mismatch",)):
                reason = exc.args[0]
            print(f"{name} | {reason}")
            invalid += 1
            continue
        if report is None:
            continue
        valid += 1
        totals.update(report["summary"])
        _show(name, report)
    print(
        f"Reports {valid} valid, {invalid} invalid | "
        f"passed {totals['passed']}/{totals['total']} | errors {totals['errors']}"
    )
    if not valid or invalid:
        return 2
    if totals["errors"] or (strict and totals["passed"] < totals["total"]):
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--strict", action="store_true", help="fail on any review flag")
    args = parser.parse_args(argv)
    try:
        return _batch(args.directory, args.strict)
    except (OSError, RecursionError):
        print("Cannot scan report directory.")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
