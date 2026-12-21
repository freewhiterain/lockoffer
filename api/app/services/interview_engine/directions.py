"""Resolve a practice direction independently of question allocation."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import case, func

from app.core.responses import APIError
from app.services.memory_engine.taxonomy import TAXONOMY

ROLES = frozenset(topic.role_category for topic in TAXONOMY.values())
# Test specific job names first, e.g. AI 产品经理 and AI Agent 后端研发.
_ROLE_PATTERNS = {
    "pm": r"产品经理|产品策划|product manager|\bpm\b",
    "ops": r"运营|operations|growth marketing",
    "design": r"设计师|产品设计|交互设计|视觉设计|designer|\b(ui|ux)\b",
    "algorithm": r"算法|机器学习|大模型|智能体|人工智能|algorithm|machine learning|"
    r"\b(ai|llm|agent|rag|ml|nlp)\b",
    "frontend": r"前端|front ?end|\b(react|vue|javascript|typescript)\b",
    "data": r"数据分析|数据与分析|数据科学|数据工程|大数据|数仓|数据开发|\b(data|bi)\b",
    "backend": r"后端|服务端|后臺|后台开发|基础架构|back ?end|\b(java|python|golang|server)\b",
    "behavior": r"行为面|人力资源|\bhr\b",
}


def match_role(label: str | None) -> str | None:
    value = re.sub(r"[_\s-]+", " ", (label or "").casefold()).strip()
    if value in ROLES:
        return value
    for role, pattern in _ROLE_PATTERNS.items():
        if re.search(pattern, value, re.ASCII):
            return role
    return None


def role_expression(column):
    """Apply match_role before pagination, including to unmodified legacy labels."""
    # PostgreSQL uses \y for a word boundary. C collation gives ASCII boundaries
    # (so Python工程师 matches), as in the Python matcher above.
    value = func.btrim(func.regexp_replace(func.lower(column.collate("C")), r"[_\s-]+", " ", "g"))
    return case(
        (value.in_(sorted(ROLES)), value),
        *(
            (value.regexp_match(pattern.replace(r"\b", r"\y")), role)
            for role, pattern in _ROLE_PATTERNS.items()
        ),
    )


@dataclass(frozen=True)
class Direction:
    category: str
    source: str
    note: str | None = None


def resolve_direction(
    *,
    job_category: str | None,
    job_title: str | None,
    target_role: str | None,
    role_category: str | None = None,
    focus_topic_keys: Sequence[str] = (),
) -> Direction:
    if role_category:
        return Direction(role_category, "explicit")
    for key in focus_topic_keys:
        topic = TAXONOMY.get(key)
        if topic and topic.role_category != "behavior":
            return Direction(topic.role_category, "focus")
    job_role = match_role(job_category) or match_role(job_title)
    if job_role:
        return Direction(job_role, "job")
    profile_role = match_role(target_role)
    if profile_role:
        note = "未识别关联岗位，已采用个人求职方向。" if job_category or job_title else None
        return Direction(profile_role, "profile", note)
    return Direction("behavior", "general", "未匹配到岗位方向，本场采用通用行为题。")


def validate_focus(keys: Sequence[str], *, count: int, interview_type: str) -> None:
    if len(keys) > count:
        raise APIError(400, 40001, "指定的考点数量不能超过本场题数")
    if len(set(keys)) != len(keys):
        raise APIError(400, 40001, "请勿重复指定同一个考点")
    invalid = [key for key in keys if key not in TAXONOMY]
    if invalid:
        raise APIError(400, 40001, "请从题库选择有效考点", data={"invalid_topic_keys": invalid})
    if interview_type == "hr" and any(TAXONOMY[key].role_category != "behavior" for key in keys):
        raise APIError(400, 40001, "HR 面只支持行为考点，专业考点请切换面试轮次")
