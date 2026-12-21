"""Shared comparisons for practice sessions and recorded interviews."""

from collections.abc import Iterable
from dataclasses import dataclass
from statistics import mean

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import InterviewSession, InterviewTurn
from app.schemas.reviews import MasteryTrendPoint

ABILITY_DIMENSIONS = ("表达清晰", "结构化思考", "分析判断", "专业深度", "协作影响", "反思学习")
HISTORY_LIMIT = 11


@dataclass(frozen=True)
class Comparison:
    previous_score: int | None
    trend: list[MasteryTrendPoint]
    historical_avg: list[int | None]

    @property
    def prior_count(self) -> int:
        return max(0, len(self.trend) - 1)


def practice_attempted():
    """A missing legacy count or a genuine score of zero still permits comparison."""
    return InterviewSession.report_json["answered_count"].as_integer().is_distinct_from(0)


def _has_flagged_turn(flag: str):
    # Some older summaries omit grade provenance even though the turns retain it.
    return (
        select(InterviewTurn.id)
        .where(
            InterviewTurn.session_id == InterviewSession.id,
            InterviewTurn.evaluation_json[flag].as_boolean().is_(True),
        )
        .exists()
    )


def comparable_practice_score():
    provisional = InterviewSession.report_json["has_provisional_grades"].as_boolean()
    return and_(practice_attempted(), ~func.coalesce(provisional, _has_flagged_turn("provisional")))


def estimated_recording():
    fallback = InterviewSession.report_json["turns"].contains([{"used_fallback": True}])
    return func.coalesce(fallback, _has_flagged_turn("used_fallback"))


async def compare_sessions(
    db: AsyncSession,
    session: InterviewSession,
    *,
    is_demo: bool = False,
    provisional: bool = False,
    audio_estimate: bool = False,
    answered_count: int | None = None,
) -> Comparison:
    """Compare earlier completed rounds only. Never mix roles, modes or demo sources."""
    when = session.completed_at or session.created_at
    stored = session.report_json or {}
    invalid_practice = session.is_mock and (
        answered_count == 0
        or stored.get("answered_count") == 0
        or stored.get("has_provisional_grades") is True
    )
    if when is None or session.total_score is None or provisional or invalid_practice:
        return Comparison(None, [], [None] * len(ABILITY_DIMENSIONS))

    row = InterviewSession
    kinds = ("mock", "mock_interview") if session.is_mock else (session.session_kind,)
    query = select(
        row.id,
        row.completed_at,
        row.total_score,
        row.report_json["general_abilities"].label("abilities"),
    ).where(
        row.user_id == session.user_id,
        row.session_kind.in_(kinds),
        row.interview_type == session.interview_type,
        row.status == "completed",
        row.total_score.between(0, 100),
        row.completed_at < when,
        row.id != session.id,
    )
    if session.is_mock:
        query = query.where(comparable_practice_score())
        blueprint = session.blueprint_json or {}
        for key in ("role_category", "mode"):
            query = query.where(row.blueprint_json[key].astext == blueprint.get(key))
    elif session.session_kind == "real_audio_review":
        # Legacy reports already identify provisional scores per answer.
        query = query.where(estimated_recording().is_(audio_estimate))
    # Legacy recordings lack reliable provenance. Keep them visible but do not
    # let an unknown recording contribute to real audio trends.
    demo = row.report_json["is_demo"].as_boolean()
    if session.is_mock and not is_demo:
        query = query.where(demo.is_not(True))
    else:
        query = query.where(demo.is_(is_demo))

    query = query.order_by(row.completed_at.desc(), row.id.desc()).limit(HISTORY_LIMIT)
    history = (await db.execute(query)).all()
    trend = [
        MasteryTrendPoint(
            date=item.completed_at.date().isoformat(),
            score=item.total_score,
            session_id=item.id,
            completed_at=item.completed_at,
        )
        for item in reversed(history)
    ]
    trend.append(
        MasteryTrendPoint(
            date=when.date().isoformat(),
            score=session.total_score,
            session_id=session.id,
            completed_at=when,
        )
    )

    return Comparison(
        previous_score=history[0].total_score if history else None,
        trend=trend,
        historical_avg=_historical_averages(item.abilities for item in history),
    )


def _historical_averages(records: Iterable[object]) -> list[int | None]:
    """Average each axis independently, excluding incomplete legacy reports."""
    samples: dict[str, list[int]] = {label: [] for label in ABILITY_DIMENSIONS}
    for abilities in records:
        # Older versions filled every axis with the overall score.
        if not isinstance(abilities, dict) or abilities.get("method") not in (
            "topic_mean",
            "audio_assessment",
        ):
            continue
        labels = abilities.get("dimensions")
        values = abilities.get("current")
        if not isinstance(labels, list) or labels != list(ABILITY_DIMENSIONS):
            continue
        if not isinstance(values, list) or len(values) != len(labels):
            continue
        for label, value in zip(labels, values, strict=True):
            if type(value) is int and 0 <= value <= 100:
                samples[label].append(value)
    return [round(mean(v)) if v else None for v in samples.values()]
