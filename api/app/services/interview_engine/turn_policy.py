"""Reconcile open-question grading and the opportunity to clarify, without another call."""

import re
from typing import Any, Literal

from app.services.interview_engine.assessment import Band, Credit

Finding = Literal["一致", "缺项", "矛盾", "仅现状", "不适用"]


def only_bonus_missing(marks: list[Credit], rubric: list[dict[str, Any]]) -> bool:
    """Extra credit affects the score but must not force another turn."""
    required = [
        mark
        for mark, criterion in zip(marks, rubric, strict=True)
        if not re.match(
            r"^(?:附加分|附加项|加分项|额外加分)(?:[。.:：，,\s]|$)",
            str(criterion.get("detail", "")).strip(),
        )
    ]
    return bool(required) and len(required) < len(marks) and all(mark == "全" for mark in required)


def resolve_band(band: Band, finding: Finding | None, missing: bool) -> Band:
    """An outstanding required task is incompatible with a complete answer."""
    if band in ("无关", "颠倒", "零散"):
        return band
    if finding == "仅现状":
        return "仅分析"
    if band in ("完整", "深入", "含糊"):
        if finding == "矛盾":
            return "主干错误"
        if missing or finding == "缺项":
            return "可行但漏项"
    return band


def clarification(
    *,
    band: Band,
    finding: Finding | None,
    missing: bool,
    remaining: int,
    repeated: bool,
    previous: str,
) -> str | None:
    """Repair contradictory stop decisions without leaking model-supplied solutions."""
    if not remaining or repeated or band in ("无关", "颠倒", "零散"):
        return None
    if not missing and finding not in ("矛盾", "缺项", "仅现状"):
        return None
    if finding == "仅现状":
        return "根据刚才的分析，你会选择哪种做法，为什么？"
    if finding == "矛盾" or band == "主干错误":
        # Anchor this to the question already shown, never the model's private answer key.
        topic = previous.strip().rstrip("?？。")
        if 2 <= len(topic) <= 48 and not re.search(r"[?？\r\n]", topic):
            return f"回到「{topic}」这一步，按题目条件怎样验证刚才的结论？"
        return "按题目中的限制重新核对，刚才这一步的结论还成立吗？"
    return "对照原题，还有哪一项要求需要补充？"


# Only use the standard reasoning profile where the question requires
# deriving an objective result from multiple explicit constraints.
_NUMERALS = re.compile(
    r"\d+(?:[.:]\d+)?|[零一二两三四五六七八九十百千万]+(?=[人步次种天台个张位组本项件])"
)
_CONSTRAINTS = re.compile(
    r"计算|算出|怎么算|推算|核算|多少|分别算|最[早晚多少高低快慢]|剩余|合计|依次|顺序|排序|"
    r"连续|同时满足|各自|每[人次组]|百分点|几[位个次人件张分秒种本份步]"
)


def needs_verification(question: str, *, followup: bool) -> bool:
    if not _CONSTRAINTS.search(question) or len(_NUMERALS.findall(question)) < 2:
        return False
    # In the first turn, reserve reasoning for tasks with explicit calculations.
    # Later turns often add a single result that must be checked in context.
    return followup or bool(re.search(r"计算|算出|怎么算|核算|多少|剩余|合计|百分点", question))


def check_skipped_calculation(
    question: str, advice: list[str], hint: str | None
) -> tuple[list[str], str | None]:
    """Keep method hints after a skip, without unchecked worked numerical answers."""
    if not needs_verification(question, followup=True):
        return advice, hint
    # A value can occur in the question but still be an incorrect result.
    retained = [item for item in advice if not re.search(r"\d", item)]
    if advice and not retained:
        retained = ["从题给的初始值出发，逐步记录变化，每步核对触发条件，再判断最终结果。"]
    if hint and re.search(r"\d", hint):
        hint = None
    return retained, hint
