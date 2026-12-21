"""Use only visible claims in the submitted snapshot, never identifiers or contact fields."""

import re
from collections.abc import Iterator
from typing import Any

from app.models import Resume
from app.services.job_intake import requirement_topics

_METRIC_RE = re.compile(
    r"(?<!\d)(?<!\d[.,，])(?<!\.)"
    r"[+-]?(?:\d{1,3}(?:[,，]\d{3})+|\d+)(?:\.\d+)?\s*"
    r"(?:[千万亿]\s*(?:人|次|并发|QPS|TPS)?|[%％]|倍|ms|毫秒|秒|QPS|TPS|并发|人|天|小时)",
    re.IGNORECASE,
)


def _entries(data: dict, section: str) -> Iterator[dict[str, Any]]:
    rows = data.get(section)
    if isinstance(rows, list):
        yield from (row for row in rows if isinstance(row, dict))


def _claims(data: dict) -> Iterator[str]:
    # Older submitted snapshots may have only a free-text summary.
    if isinstance(summary := data.get("summary"), str):
        yield summary
    for section in ("projects", "internships"):
        for entry in _entries(data, section):
            for bullet in _entries(entry, "bullets"):
                if isinstance(text := bullet.get("text"), str):
                    yield text
    for row in _entries(data, "skills"):
        if isinstance(items := row.get("items"), str):
            yield items


def extract_resume_metrics(resume: Resume | None) -> list[str]:
    if not resume or not isinstance(resume.content_json, dict):
        return []
    found = []
    for claim in _claims(resume.content_json):
        for match in _METRIC_RE.finditer(claim):
            metric = re.sub(r"\s+", "", match[0]).replace("，", ",").replace("％", "%")
            if metric not in found:
                found.append(metric)
            if len(found) == 20:
                return found
    return found


# Excerpts can enter a provider request. Ignore pasted contact lines and URLs.
_CONTACT = re.compile(r"@|https?://|(?:\+?86[- ]?)?1[3-9](?:[ -]?\d){9}(?!\d)", re.I)


def _safe_line(value: object, limit: int) -> str:
    if not isinstance(value, str) or _CONTACT.search(value):
        return ""
    line = value.strip()
    if len(line) <= limit:
        return line
    # Do not crop halfway through a number, a negation or a condition.
    return line[: line.rfind("。", 0, limit) + 1]


def topic_excerpts(resume: Resume | None) -> dict[str, str]:
    """Match a single bullet per topic. Never borrow a number from an adjacent bullet."""
    if not resume or not isinstance(resume.content_json, dict):
        return {}
    matched = {}
    for section, name in (("projects", "name"), ("internships", "company")):
        for entry in _entries(resume.content_json, section):
            title = _safe_line(entry.get(name), 80)
            for bullet in _entries(entry, "bullets"):
                line = _safe_line(bullet.get("text"), 240)
                if not line:
                    continue
                excerpt = f"{title} · {line}" if title else line
                for topic in requirement_topics({"text": line}):
                    matched.setdefault(topic.topic_key, excerpt)
                matched.setdefault("beh.project_ownership", excerpt)
    return matched
