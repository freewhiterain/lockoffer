"""Order private practice suggestions without rewriting or discarding excerpts."""

import re

from app.providers.question_search import keyword_pattern
from app.schemas.question_search import DiscoveredItem
from app.services.interview_engine.directions import match_role

_FUNCTION = re.compile(r"(?:开发|研发|测试|运维|策划|运营|管理|分析师?|设计师?)$")
_JOB_FOCUS = re.compile(
    r"(产品经理|项目经理|设计师|架构师|分析师|顾问)"
    r"(?:的|需要?|应|要|具备|哪些|什么|有|核心|岗位|主要|关键){0,5}"
    r"(?:职责|能力|技能|素质|工作内容)"
)
_OPENER = re.compile(r"自我介绍|离职的?原因|职业规划|期望薪资|兴趣爱好|最喜欢")
_PRACTICAL = re.compile(r"原理|机制|架构|流程|设计(?!师)|实现|调试|排查|优化|评估|定位|故障")
_COMPARISON = re.compile(r"对比|比较|区别|差异|异同|优缺点|权衡|选择|选型")


def rank_web_candidates(role_key: str, items: list[DiscoveredItem]) -> list[DiscoveredItem]:
    """Use the question itself. A matching page title may cover several unrelated jobs."""
    if len(items) < 2:
        return items
    exact = re.compile(keyword_pattern(role_key), re.I)
    stem = _FUNCTION.sub("", role_key).strip()
    domain = re.compile(keyword_pattern(stem), re.I) if 2 <= len(stem) < len(role_key) else None
    category = match_role(role_key)

    def priority(item: DiscoveredItem) -> tuple[int, int]:
        if item.feedback == "useful":
            return 3, 0
        text = item.question_text
        focus = _JOB_FOCUS.search(text)
        if (
            focus
            and focus[1] not in role_key
            and (not category or match_role(focus[1]) != category)
        ):
            return -1, 0
        signal = 2 if _PRACTICAL.search(text) else int(_COMPARISON.search(text) is not None)
        if not signal and _OPENER.search(text):
            return -1, 0
        if exact.search(text):
            return 2, signal
        # A matching job focus can use an alias (for example, PM and 产品经理).
        if focus or (domain and domain.search(text)):
            return 1, signal
        return 0, signal

    # Stable ties retain the store's recency and fingerprint order, including pinned items.
    return sorted(items, key=priority, reverse=True)
