"""Compute the available preparation time when a sprint is opened."""

from datetime import datetime, timedelta
from math import ceil

from pydantic import AwareDatetime, Field

from app.schemas.sprint import SprintPackContent, StrictSprintModel


class PreparationStep(StrictSprintModel):
    title: str = Field(min_length=1, max_length=40)
    minutes: int = Field(ge=0)
    tasks: list[str] = Field(min_length=1, max_length=3)


class SprintTiming(StrictSprintModel):
    interview_at: AwareDatetime | None
    hours_until_interview: int | None = Field(ge=0)
    preparation_plan: list[PreparationStep] = Field(min_length=1, max_length=3)


def _focus(content: SprintPackContent) -> str:
    if content.rescue_cards:
        return f"挑出「{content.rescue_cards[0].topic_label}」容易混淆的一点，试着讲清楚。"
    if content.top_questions:
        return f"不看提纲，试答「{content.top_questions[0].topic_label}」的第一题。"
    return f"选一段经历，说明它如何对应「{content.job_title}」的要求。"


def _steps(content: SprintPackContent, budget: int) -> list[PreparationStep]:
    if not budget:
        return [
            PreparationStep(
                title="准备入场", minutes=0, tasks=["确认面试地点或会议链接，准备好简历。"]
            )
        ]

    focus = _focus(content)
    if budget < 15:
        return [PreparationStep(title="口头热身", minutes=min(5, budget), tasks=[focus])]

    # Use a short warm-up close to the interview, or a longer rehearsal earlier on.
    review = PreparationStep(
        title="回顾重点",
        minutes=20 if budget >= 45 else 10,
        tasks=[focus, "用一个具体例子说明你的判断，补上验证方法。"],
    )
    closing = PreparationStep(
        title="准备反问",
        minutes=5,
        tasks=[content.reverse_questions[0]],
    )
    if budget < 45:
        return [review, closing]

    first = content.top_questions[0].topic_label if content.top_questions else content.job_title
    rehearsal = PreparationStep(
        title="模拟追问",
        minutes=25 if budget >= 50 else 20,
        tasks=[
            f"围绕「{first}」练习解释方案取舍。",
            "录下回答，回听后把含糊的一处换成亲手做过的事。",
        ],
    )
    return [review, rehearsal, closing]


def sprint_timing(
    content: SprintPackContent, *, now: datetime, remaining: timedelta | None
) -> SprintTiming:
    # Never allocate the last five minutes. With no interview, offer a regular session.
    budget = 50 if remaining is None else max(0, remaining // timedelta(minutes=1) - 5)
    return SprintTiming(
        interview_at=now + remaining if remaining is not None else None,
        hours_until_interview=ceil(remaining / timedelta(hours=1))
        if remaining is not None
        else None,
        preparation_plan=_steps(content, budget),
    )
