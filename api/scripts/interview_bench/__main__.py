"""Run from api/ with python -m scripts.interview_bench. Offline unless --live."""

import argparse
import asyncio
import json
from pathlib import Path

from pydantic import ValidationError

from scripts.interview_bench.live import run_live
from scripts.interview_bench.metrics import compare_runs
from scripts.interview_bench.report import render
from scripts.interview_bench.suite import SUITES, fingerprint, load_suite

SETS = {"all": SUITES, "calibration": ("backend", "controls"), "transfer": ("transfer",)}


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--live", action="store_true", help="call the configured paid model")
    source.add_argument("--replay", type=Path, help="render previously recorded JSON offline")
    parser.add_argument("--suite", choices=SETS, default="all")
    parser.add_argument("--mode", choices=("text", "voice"), default="text")
    parser.add_argument("--repeat", type=int, choices=range(1, 6), default=1)
    parser.add_argument("--baseline", type=Path, help="compare with matching JSON")
    parser.add_argument("--out", type=Path, help="new output directory for JSON and HTML")
    parser.add_argument("--strict", action="store_true", help="fail on any review flag")
    args = parser.parse_args(argv)
    if (args.live or args.replay) and not args.out:
        parser.error("specify a new --out directory")
    if not args.live and not args.replay and (args.out or args.baseline or args.strict):
        parser.error("use --live or --replay to produce a report")
    return args


def _read(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("version") != 1 or not data.get("rows"):
        raise ValueError("invalid report")
    return data


def _live(args: argparse.Namespace, baseline: dict | None) -> dict | None:
    groups = load_suite(SETS[args.suite])
    rows = [
        {"key": f"{g.id}/{case.id}", "run": run, "issues": []}
        for run in range(1, args.repeat + 1)
        for g in groups
        for case in g.cases
    ]
    digest = fingerprint(groups)
    print(f"{args.suite} {digest[:12]} | {len(rows)} cases | up to {3 * len(rows)} calls")
    if not args.live:
        print("Offline validation only. Supply --live and --out to run the paid benchmark.")
        return None
    if baseline:
        # Check the entire matching set before spending any tokens.
        compare_runs(
            dict(version=1, suite_hash=digest, mode=args.mode, repeat=args.repeat, rows=rows),
            baseline,
        )
    return asyncio.run(run_live(groups, args.mode, args.repeat))


def execute(args: argparse.Namespace) -> int:
    baseline = _read(args.baseline) if args.baseline else None
    if args.out:
        args.out.mkdir(parents=True, exist_ok=False)
    report = _read(args.replay) if args.replay else _live(args, baseline)
    if report is None:
        return 0
    regressions = compare_runs(report, baseline) if baseline else []
    destination = args.out / "report.json"
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    destination.with_suffix(".html").write_text(render(report, baseline), encoding="utf-8")
    stats = report["summary"]
    print(destination.with_suffix(".html"))
    print(json.dumps(stats))
    if regressions:
        print("New issues:", ", ".join(regressions))
    failed = stats["errors"] or regressions or (args.strict and stats["passed"] < stats["total"])
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    try:
        return execute(args)
    except ValidationError as exc:
        print(f"Invalid settings or fixtures ({exc.error_count()} validation errors)")
    except FileExistsError:
        print("Output already exists. Choose a new directory.")
    except (ValueError, OSError, RuntimeError, KeyError, TypeError) as exc:
        print(f"Cannot run benchmark: {type(exc).__name__}. Check inputs and model settings.")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
