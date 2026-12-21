"""Keep follow-up expression grades separate from the whole-answer score."""

import re
from collections import Counter
from collections.abc import Sequence
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError

from app.services.interview_engine.turn_policy import compact, declines_followup

CLARITY_INSTRUCTION = (
    "\n仅结算时可附 followup_clarity。只评候选人亲历的同一具名项目，"
    "project 必须是候选人本题回答中的完整项目名，多项目或无法确认时省略。"
    "followup_index 从 1 起，不含初答。每次追问至多一条，quote 必须逐字取自对应补答"
    "（连续4至120字）。只评个人贡献与分工 beh.project_ownership 或方案取舍 beh.tradeoff。"
    "独立按当次补答的表达清晰度给整数分，未讲清责任或取舍依据低于60，"
    "讲清为60至100。不得照搬整题分。技术正误、假设题、放弃、复述不评。"
)


class FollowupClarity(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    followup_index: int = Field(ge=1, le=12)
    score: int = Field(ge=0, le=100)
    quote: str = Field(min_length=4, max_length=120)
    project: str = Field(min_length=2, max_length=240)
    topic_key: Literal["beh.project_ownership", "beh.tradeoff"]


def _parsed_grades(value: object) -> list[FollowupClarity]:
    """Malformed optional evidence must never invalidate the main grade."""
    if not isinstance(value, list) or len(value) > 12:
        return []
    counts: Counter[int] = Counter()
    parsed = []
    for row in value:
        if isinstance(row, FollowupClarity):
            row = row.model_dump()
        if not isinstance(row, dict) or type(index := row.get("followup_index")) is not int:
            continue
        counts[index] += 1
        try:
            parsed.append(FollowupClarity.model_validate(row))
        except ValidationError:
            continue
    return [item for item in parsed if counts[item.followup_index] == 1]


ClarityGrades = Annotated[
    list[FollowupClarity], Field(max_length=12), BeforeValidator(_parsed_grades)
]

_PROMPTS = {
    "beh.project_ownership": re.compile(
        r"分工|职责|贡献|亲自|独立|主导|承担|产出|交付|角色|拍板|"
        r"(?:你|谁|本人|自己|个人|团队).{0,20}(?:负责|做了|做的|完成)|"
        r"^(?:具体|主要)?负责|谁做|由你|你和团队|你(?:具体|当时)?做什么"
    ),
    "beh.tradeoff": re.compile(
        r"取舍|权衡|选型|备选|方案对比|利弊|代价|"
        r"(?:当时|当初|最终|你们?|项目).{0,15}(?:选|采用)|"
        r"(?:为什么|为何)(?:没|不)?(?:用|选|采用)"
    ),
}
_GENERIC_PROJECT = re.compile(r"(?:这|那|上|某|本|该|我们|我的|之前的)?个?(?:项目|系统|平台|经历)")
_HYPOTHETICAL = re.compile(r"假如|假设|如果|要是|会怎么|会如何")


def _supported(item: FollowupClarity, question: str, replies: Sequence[str]) -> bool:
    reply = replies[item.followup_index]
    return (
        bool(_PROMPTS[item.topic_key].search(question))
        and not _HYPOTHETICAL.search(question)
        and not declines_followup(reply)
        and len(compact(item.quote)) >= 4
        and item.quote in reply
        and sum(item.quote in text for text in replies) == 1
        and item.project == item.project.strip()
        and len(compact(item.project)) >= 2
        and not _GENERIC_PROJECT.fullmatch(compact(item.project))
        and any(item.project in text for text in replies)
    )


def verified_clarity(
    grades: object, *, replies: Sequence[str], questions: Sequence[str]
) -> list[FollowupClarity]:
    """Replies include the opening answer. Questions contain only actual follow-ups."""
    if len(replies) != len(questions) + 1 or not all(
        isinstance(text, str) and text.strip() for text in (*replies, *questions)
    ):
        return []
    supported = [
        item
        for item in _parsed_grades(grades)
        if item.followup_index <= len(questions)
        and _supported(item, questions[item.followup_index - 1], replies)
    ]
    if len({item.project for item in supported}) != 1:
        return []
    return sorted(supported, key=lambda item: item.followup_index)


def clarity_pair(grades: object, *, count: int) -> dict[str, list[dict]]:
    """Attach only the most recent *actual* pair, never bridge a missing grade."""
    if count < 2:
        return {}
    pair = sorted(_parsed_grades(grades), key=lambda item: item.followup_index)[-2:]
    if [item.followup_index for item in pair] != [count - 1, count]:
        return {}
    left, right = pair
    if left.project != right.project or compact(left.quote) == compact(right.quote):
        return {}
    return {"followup_clarity": [item.model_dump() for item in pair]}
