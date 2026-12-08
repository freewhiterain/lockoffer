from __future__ import annotations

_CORRECTION_PREFIX = "__lockoffer_correction__:"


def extract_correction_note(evidence_ids: list[str]) -> str | None:
    for value in evidence_ids:
        if value.startswith(_CORRECTION_PREFIX):
            return value.removeprefix(_CORRECTION_PREFIX)
    return None


def public_evidence_ids(evidence_ids: list[str]) -> list[str]:
    return [value for value in evidence_ids if not value.startswith(_CORRECTION_PREFIX)]


def replace_correction_note(evidence_ids: list[str], note: str | None) -> list[str]:
    visible_ids = public_evidence_ids(evidence_ids)
    if note is not None:
        visible_ids.append(f"{_CORRECTION_PREFIX}{note}")
    return visible_ids
