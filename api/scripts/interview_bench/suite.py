"""Versioned synthetic interviews. Expectations are local and never enter model inputs."""

import hashlib
from pathlib import Path
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

ROOT = Path(__file__).resolve().parents[2] / "benchmarks" / "interview"
SUITES = ("backend", "controls", "transfer")
SETS = {
    "all": SUITES,
    "calibration": ("backend", "controls"),
    "transfer": ("transfer",),
    "dialogue": ("dialogue",),
    "holdout": ("dialogue_holdout",),
    "validation": ("validation",),
    "fieldwork": ("fieldwork",),
    "confirmation": ("confirmation",),
    "reserve": ("reserve",),
}
LADDER = ("giveup", "wrong", "fragment", "partial", "complete", "advanced")
Identifier = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,40}$")]
Text = Annotated[str, Field(min_length=1, max_length=2000)]
Score = Annotated[int, Field(ge=0, le=100)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Criterion(StrictModel):
    point: Text
    detail: Text
    weight: int = Field(gt=0, le=100)


class Case(StrictModel):
    id: Identifier
    answer: Text
    min_score: Score
    max_score: Score
    followup: bool
    reason: Text
    targets: list[Text] = []
    reply: Text | None = None
    equivalent_to: Identifier | None = None
    # Omit absent second turns to preserve all original recording fingerprints.
    second_targets: list[Text] = Field(default_factory=list, exclude_if=lambda v: not v)
    second_reply: Text | None = Field(default=None, exclude_if=lambda v: v is None)

    @property
    def expected_turns(self) -> int:
        return int(self.followup) + int(bool(self.second_targets))

    @model_validator(mode="after")
    def validate_expectations(self) -> Self:
        if self.min_score > self.max_score:
            raise ValueError("inverted score interval")
        if self.followup != bool(self.targets) or (self.reply and not self.followup):
            raise ValueError("a follow-up needs a target and only a follow-up can have a reply")
        if bool(self.second_targets) != bool(self.second_reply) or (
            self.second_reply and not self.reply
        ):
            raise ValueError("a second exchange requires both replies and target sets")
        return self


class Group(StrictModel):
    id: Identifier
    role: Text
    question: Text
    ladder: bool = True
    rubric: list[Criterion] = []
    cases: list[Case] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_group(self) -> Self:
        ids = tuple(case.id for case in self.cases)
        if len(set(ids)) != len(ids) or (self.ladder and ids != LADDER):
            raise ValueError("expected unique cases in ladder order")
        for index, case in enumerate(self.cases):
            if case.equivalent_to and case.equivalent_to not in ids[:index]:
                raise ValueError("comparison requires a preceding case")
        if self.rubric:
            if sum(item.weight for item in self.rubric) != 100:
                raise ValueError("weights must total 100")
            if len({item.point for item in self.rubric}) != len(self.rubric):
                raise ValueError("duplicate criterion")
        return self


_GROUPS = TypeAdapter(list[Group])


def load_suite(names: tuple[str, ...] = SUITES) -> list[Group]:
    groups = []
    for name in names:
        if not any(name in suite for suite in SETS.values()):
            raise ValueError(f"unknown suite: {name}")
        rows = _GROUPS.validate_json((ROOT / f"{name}.json").read_bytes())
        if not rows:
            raise ValueError(f"empty suite: {name}")
        groups.extend(rows)
    if not groups or len({group.id for group in groups}) != len(groups):
        raise ValueError("expected unique question groups")
    return groups


def fingerprint(groups: list[Group]) -> str:
    return hashlib.sha256(_GROUPS.dump_json(groups)).hexdigest()
