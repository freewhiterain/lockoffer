"""The grader classifies evidence. Only the application calculates percentages."""

from typing import get_args

import pytest

from app.services.interview_engine.assessment import BANDS, GRADING_SCALE, Band, resolve_score


def test_every_open_band_has_one_documented_value():
    assert set(get_args(Band)) == set(BANDS)
    for label, score in BANDS.items():
        assert f"{label}{score}" in GRADING_SCALE
        assert resolve_score(label, []) == score
    assert BANDS["仅分析"] < 65 <= BANDS["可行但漏项"] < BANDS["完整"]


@pytest.mark.parametrize(
    ("weights", "marks", "expected"),
    [
        ([2, 1], ["全", "无"], 67),
        ([1, 2], ["全", "无"], 33),
        ([1, 3, 6], ["无", "半", "全"], 75),
        ([1, 2, 9], ["半", "半", "半"], 50),
        ([1, 1], ["无", "无"], 0),
        ([10**100, 1], ["全", "全"], 100),
    ],
)
def test_credit_uses_original_order_and_sum_of_weights(weights, marks, expected):
    assert resolve_score(marks, [{"weight": w} for w in weights]) == expected


@pytest.mark.parametrize(
    ("marks", "length"),
    [("完整", 2), ([], 0), (["半"], 0), (["全"], 2), (["全", "半"], 1)],
)
def test_incomplete_or_incompatible_marks_cannot_change_the_denominator(marks, length):
    with pytest.raises(ValueError):
        resolve_score(marks, [{"weight": 1}] * length)
