"""Validate a recording before comparison and recheck it without a model call."""

from pathlib import Path
from typing import Literal

from pydantic import Field, NonNegativeInt

from scripts.interview_bench.grading import Observation, review
from scripts.interview_bench.metrics import check_repeatability, compare_answers, summarize
from scripts.interview_bench.suite import SETS, Group, StrictModel, fingerprint, load_suite


class Recording(StrictModel):
    version: Literal[1]
    suite_hash: str
    mode: Literal["text", "voice"]
    revision: str
    created_at: str
    model: str
    repeat: int = Field(ge=1, le=5)
    summary: dict[str, NonNegativeInt]
    rows: list[dict] = Field(min_length=1)


def _check_summary(saved: Recording) -> None:
    # Old issue labels may be stale, but the original counters must agree with the rows.
    stats = saved.summary
    expected = summarize(saved.rows, stats["ordered"], stats["pairs"], stats["unstable"])
    if stats != expected or stats["ordered"] > stats["pairs"]:
        raise ValueError("inconsistent recording summary")


def _recheck_group(group: Group, run: int, index: dict) -> list[dict]:
    batch = []
    for case in group.cases:
        original = index.pop((f"{group.id}/{case.id}", run))
        # Early v1 recordings omitted this field. Keep every other row check strict.
        original = {"review_hint": None, **original}
        obs = Observation.model_validate({k: original[k] for k in Observation.model_fields})
        if obs.row(group, case, run) != original or len(obs.followups) != len(obs.replies):
            raise ValueError("recording does not match the test case")
        if (obs.score is None) != bool(obs.error):
            raise ValueError("invalid score or error")
        review(obs, case, group)
        batch.append(obs.row(group, case, run))
    return batch


def read_report(path: Path) -> dict:
    saved = Recording.model_validate_json(path.read_bytes())
    groups = next(
        (g for names in SETS.values() if fingerprint(g := load_suite(names)) == saved.suite_hash),
        None,
    )
    if groups is None:
        raise ValueError("unknown suite revision")
    index = {(row["key"], row["run"]): row for row in saved.rows}
    if len(index) != len(saved.rows):
        raise ValueError("duplicate recorded cases")
    rows = []
    ordered = pairs = 0
    for run in range(1, saved.repeat + 1):
        for group in groups:
            batch = _recheck_group(group, run, index)
            better, count = compare_answers(group, batch)
            ordered += better
            pairs += count
            rows.extend(batch)
    if index:
        raise ValueError("unexpected cases")
    _check_summary(saved)
    stats = summarize(rows, ordered, pairs, check_repeatability(rows))
    return saved.model_dump(exclude={"summary", "rows"}) | {"rows": rows, "summary": stats}
