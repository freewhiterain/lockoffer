"""Keep imported and historical grading criteria on the same scale."""

from typing import Any


def parse_rubric(value: object) -> list[dict[str, Any]]:
    """Reject the entire scale if a malformed item would change relative weights."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("expected a list of criteria")
    criteria = []
    for index, item in enumerate(value, 1):
        point = item.get("point") if isinstance(item, dict) else None
        if not isinstance(point, str) or not point.strip():
            raise ValueError(f"criterion {index} requires a point")
        weight = item.get("weight", 20)
        if isinstance(weight, str) and weight.strip().isdecimal():
            weight = int(weight)
        if isinstance(weight, bool) or not isinstance(weight, int) or weight <= 0:
            raise ValueError(f"criterion {index} requires a positive integer weight")
        criteria.append({**item, "point": point.strip(), "weight": weight})
    return criteria


def usable_rubric(value: object) -> list[dict[str, Any]]:
    """Existing sessions with unusable criteria can still use structural scoring."""
    try:
        return parse_rubric(value)
    except ValueError:
        return []
