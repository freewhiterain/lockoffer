from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

_DATA_PATH = Path(__file__).with_name("taxonomy_data.json")
_PUNCTUATION_RE = re.compile(r"[\s，。！？、；：“”‘’\"'.,!?;:\-()（）+&/]+")


@dataclass(frozen=True)
class Topic:
    topic_key: str
    topic_label: str
    domain_group: str
    shared_factor: str
    aliases: tuple[str, ...]
    role_category: str
    technical: bool


def normalize_term(value: str) -> str:
    return _PUNCTUATION_RE.sub("", value).casefold()


def _load_taxonomy() -> tuple[dict[str, Topic], tuple[tuple[str, Topic], ...], frozenset[str]]:
    raw = json.loads(_DATA_PATH.read_text(encoding="utf-8"))
    topics: dict[str, Topic] = {}
    aliases: list[tuple[str, Topic]] = []
    for group in raw["groups"]:
        for topic_key, topic_label, domain_group, shared_factor, raw_aliases in group["topics"]:
            topic = Topic(
                topic_key=topic_key,
                topic_label=topic_label,
                domain_group=domain_group,
                shared_factor=shared_factor,
                aliases=tuple(raw_aliases),
                role_category=group["role_category"],
                technical=group["technical"],
            )
            if topic_key in topics:
                raise ValueError(f"duplicate memory topic key: {topic_key}")
            topics[topic_key] = topic
            for alias in (*raw_aliases, topic_label):
                normalized_alias = normalize_term(alias)
                if normalized_alias:
                    aliases.append((alias, topic))
    blocked = frozenset(normalize_term(term) for term in raw["blocked_terms"])
    if len(topics) < 150:
        raise ValueError(
            f"controlled memory taxonomy needs at least 150 topics, found {len(topics)}"
        )
    return topics, tuple(aliases), blocked


TAXONOMY, _ALIASES, _BLOCKED_TERMS = _load_taxonomy()


@dataclass(frozen=True, slots=True)
class Mention:
    topic: Topic
    start: int
    end: int
    specificity: int


def _alias_pattern(alias: str) -> re.Pattern[str]:
    # ASCII boundaries let Chinese prose touch an acronym, but disallow ACK in Webpack.
    left = r"(?<![a-z0-9_])" if alias[0].isascii() and alias[0].isalnum() else ""
    right = r"(?![a-z0-9_])" if alias[-1].isascii() and alias[-1].isalnum() else ""
    pieces = re.split(
        r"[\s-]+|(?<=[a-zA-Z0-9])(?=[\u3400-\u9fff])|(?<=[\u3400-\u9fff])(?=[a-zA-Z0-9])", alias
    )
    body = r"[\s-]*".join(re.escape(p) for p in pieces if p)
    # The framework React and the prompting technique ReAct are different concepts.
    if alias == "ReAct":
        body = r"(?-i:ReAct)"
    return re.compile(left + body + right, re.ASCII | re.IGNORECASE)


_PATTERNS = tuple(
    (normalize_term(alias), _alias_pattern(alias), topic) for alias, topic in _ALIASES
)


def topic_mentions(text: str) -> list[Mention]:
    """Find the most specific verified span per topic in the original text."""
    normalized = normalize_term(text)
    found: dict[str, Mention] = {}
    for term, pattern, topic in _PATTERNS:
        if term not in normalized:
            continue
        previous = found.get(topic.topic_key)
        if previous and previous.specificity >= len(term):
            continue
        if match := pattern.search(text):
            found[topic.topic_key] = Mention(topic, match.start(), match.end(), len(term))
    return list(found.values())


@lru_cache(maxsize=512)
def normalize_topic(candidate: str) -> Topic | None:
    value = candidate.strip()
    if not value:
        return None
    direct = TAXONOMY.get(value)
    if direct is not None:
        return direct
    normalized = normalize_term(value)
    if not normalized or any(term and term in normalized for term in _BLOCKED_TERMS):
        return None
    matches = topic_mentions(value)
    if not matches:
        return None
    longest = max(item.specificity for item in matches)
    best = [item.topic for item in matches if item.specificity == longest]
    return best[0] if len(best) == 1 else None
