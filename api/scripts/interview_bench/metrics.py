"""Local checks over final grades. Missing rows or errors never improve pass rates."""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from typing import Any

from scripts.interview_bench.suite import Group

Row = dict[str, Any]


def compare_answers(group: Group, rows: list[Row]) -> tuple[int, int]:
    """One group, one run. Allow a five-point drift for equivalent responses."""
    previous = {}
    ordered = pairs = 0
    for case, row in zip(group.cases, rows, strict=True):
        score = row["score"]
        if group.ladder and previous:
            pairs += 1
            last = next(reversed(previous.values()))
            if last is not None and score is not None:
                if score > last:
                    ordered += 1
                else:
                    row["issues"].append("未高于前一档得分")
        if case.equivalent_to:
            other = previous[case.equivalent_to]
            if score is not None and other is not None and abs(score - other) > 5:
                row["issues"].append("与等价回答相差超过 5 分")
        previous[case.id] = score
    return ordered, pairs


def check_repeatability(rows: list[Row]) -> int:
    samples = defaultdict(list)
    for row in rows:
        if not row["error"]:
            samples[row["key"]].append(row)
    unstable = 0
    for group in samples.values():
        scores = [row["score"] for row in group]
        counts = {len(row["followups"]) for row in group}
        if max(scores) - min(scores) > 5 or len(counts) > 1:
            unstable += 1
            for row in group:
                row["issues"].append("复测分差超过 5 分或追问次数变化")
    return unstable


def latency_percentiles(values: list[int]) -> tuple[int | None, int | None]:
    if not values:
        return None, None
    latency = sorted(values)
    return round(statistics.median(latency)), latency[math.ceil(len(latency) * 0.95) - 1]


def summarize(rows: list[Row], ordered: int, pairs: int, unstable: int) -> dict[str, int]:
    p50, p95 = latency_percentiles([ms for row in rows for ms in row["latencies_ms"]])
    calls = [call for row in rows for call in row["calls"]]
    valid = [row for row in rows if not row["error"]]
    return dict(
        total=len(rows),
        passed=sum(not row["issues"] for row in valid),
        errors=len(rows) - len(valid),
        in_band=sum(row["min_score"] <= row["score"] <= row["max_score"] for row in valid),
        decisions=sum(len(r["followups"]) == int(r["expect_followup"]) for r in valid),
        ordered=ordered,
        pairs=pairs,
        unstable=unstable,
        calls=len(calls),
        tokens=sum(c.get("total_tokens", 0) for c in calls),
        missing_usage=sum("total_tokens" not in c for c in calls),
        p50_ms=p50 or 0,
        p95_ms=p95 or 0,
    )


def compare_runs(current: Row, baseline: Row) -> list[str]:
    for field in ("version", "suite_hash", "mode", "repeat"):
        if current[field] != baseline[field]:
            raise ValueError(f"incompatible baseline: {field}")
    old = {(r["key"], r["run"]): r for r in baseline["rows"]}
    keys = {(r["key"], r["run"]) for r in current["rows"]}
    if (
        keys != old.keys()
        or len(keys) != len(baseline["rows"])
        or len(keys) != len(current["rows"])
    ):
        raise ValueError("incomplete or duplicate cases")
    regressions = []
    for row in current["rows"]:
        key = row["key"], row["run"]
        if set(row["issues"]) - set(old[key]["issues"]):
            regressions.append(f"{key[0]}#{key[1]}")
    return regressions
