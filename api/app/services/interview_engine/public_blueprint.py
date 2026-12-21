"""Expose only planning metadata to the browser during practice."""

from typing import Any

from app.services.interview_engine.blueprint import QUOTA_TYPES

_PLAN_FIELDS = (
    "mode",
    "interview_type",
    "total_questions",
    "role_category",
    "role_source",
    "role_note",
    "resume_revision_id",
    "resume_version",
)
_SLOT_FIELDS = (
    "order",
    "topic_key",
    "topic_label",
    "domain_group",
    "quota_type",
    "difficulty_level",
    "selection_reason",
    "is_focus",
)


def _scalars(source: object, fields: tuple[str, ...]) -> dict[str, Any]:
    """Never copy nested JSON through an otherwise public field."""
    if not isinstance(source, dict):
        return {}
    return {
        key: source[key]
        for key in fields
        if key in source and (source[key] is None or isinstance(source[key], (str, int, float)))
    }


def public_blueprint(blueprint: object) -> dict[str, Any] | None:
    """Build a detached view, leaving the full grading and retry context in storage."""
    if not isinstance(blueprint, dict):
        return None
    result = _scalars(blueprint, _PLAN_FIELDS)
    if isinstance(strategy := blueprint.get("strategy"), dict):
        result["strategy"] = _scalars(
            strategy, ("mode", "days_until", "exploration", "target_weight")
        )
    if isinstance(quotas := blueprint.get("quotas"), dict):
        result["quotas"] = _scalars(quotas, QUOTA_TYPES)
    if isinstance(coverage := blueprint.get("coverage"), dict):
        summary = _scalars(coverage, ("distinct_topics", "bank_questions", "focus_share"))
        if isinstance(by_quota := coverage.get("by_quota"), dict):
            summary["by_quota"] = _scalars(by_quota, QUOTA_TYPES)
        if isinstance(keys := coverage.get("focus_topic_keys"), list):
            summary["focus_topic_keys"] = [key for key in keys if isinstance(key, str)]
        result["coverage"] = summary
    if isinstance(slots := blueprint.get("slots"), list):
        # The client indexes the list by turn number. Keep malformed slots in place.
        result["slots"] = [_scalars(slot, _SLOT_FIELDS) for slot in slots]
    return result
