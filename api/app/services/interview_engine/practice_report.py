"""Generate the same validated practice report for finish, replay and legacy sessions."""

import re
from statistics import mean

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import InterviewSession, InterviewTurn
from app.schemas.reviews import (
    AudioReviewReport,
    AudioReviewTurnReport,
    GeneralAbilities,
    SpeechStats,
    TopicRadarItem,
)
from app.services.interview_engine.reporting import ABILITY_DIMENSIONS, compare_sessions
from app.services.memory_engine.quotes import verify_quote
from app.services.memory_engine.taxonomy import TAXONOMY

# Scores below are averages of relevant graded questions, not separate personality
# estimates. Leave unrelated dimensions empty instead of inferring them from length.
_TOPIC_AXIS = {
    "beh.conflict": "协作影响",
    "pm.collaboration": "协作影响",
    "design.handoff": "协作影响",
    "beh.tradeoff": "分析判断",
    "beh.troubleshoot": "分析判断",
    "pm.ab_test": "分析判断",
    "design.research": "分析判断",
    "beh.project_ownership": "结构化思考",
    "pm.metrics_tree": "结构化思考",
    "design.information_architecture": "结构化思考",
    "beh.motivation": "表达清晰",
}


class PracticeReport(AudioReviewReport):
    """Retain fields consumed by existing session summaries."""

    total_score: int
    summary: str
    weak_topics: list[TopicRadarItem]
    turn_count: int
    answered_count: int


def _turn_report(number: int, turn: InterviewTurn) -> AudioReviewTurnReport:
    evaluation = turn.evaluation_json or {}
    topic = TAXONOMY.get(turn.topic_key)
    answer = turn.answer_text or ""
    quote = evaluation.get("evidence_quote") or evaluation.get("quote")
    if not isinstance(quote, str) or quote not in answer or not verify_quote(quote, answer):
        quote = None
    return AudioReviewTurnReport(
        turn_index=number,
        topic_key=turn.topic_key,
        topic_label=topic.topic_label if topic else turn.topic_key,
        question_text=turn.question_text,
        answer_text=answer or "本题未作答。",
        score=turn.score or 0,
        followups=[
            item["question"]
            for item in (turn.followups_json or [])
            if isinstance(item, dict) and item.get("question")
        ],
        quote=quote,
        quote_verified=quote is not None,
        strengths=evaluation.get("strengths", [])[:6],
        blindspots=evaluation.get("blindspots", evaluation.get("improvements", []))[:6],
        reference_answer=evaluation.get("reference_answer")
        or "建议结合项目背景、个人动作和结果补充回答。",
        used_fallback=bool(evaluation.get("used_fallback", False)),
    )


def _abilities(
    numbered_turns: list[tuple[int, InterviewTurn]], history: list[int | None]
) -> GeneralAbilities:
    evidence: dict[str, list[int]] = {label: [] for label in ABILITY_DIMENSIONS}
    scores = {}
    for number, turn in numbered_turns:
        topic = TAXONOMY.get(turn.topic_key)
        if topic is None or turn.score is None or not turn.answer_text:
            continue
        if (turn.evaluation_json or {}).get("skipped"):
            continue
        label = _TOPIC_AXIS.get(turn.topic_key)
        if label is None and topic.role_category != "behavior":
            label = "专业深度"
        if label:
            evidence[label].append(number)
            scores[number] = turn.score
    return GeneralAbilities(
        dimensions=list(ABILITY_DIMENSIONS),
        current=[
            round(mean(scores[i] for i in indices)) if indices else None
            for indices in evidence.values()
        ],
        historical_avg=history,
        method="topic_mean",
        evidence_turns=evidence,
    )


def _speech_stats(turns: list[InterviewTurn], *, is_demo: bool) -> SpeechStats:
    spoken = [
        t for t in turns if t.audio_duration_sec and t.audio_duration_sec > 0 and t.answer_text
    ]
    seconds = sum(t.audio_duration_sec for t in spoken)
    words = sum(len(re.findall(r"[A-Za-z0-9]+|[\u3400-\u9fff]", t.answer_text)) for t in spoken)
    measured = not is_demo and seconds > 0 and words > 0
    return SpeechStats(
        followup_count=sum(len(t.followups_json or []) for t in turns),
        duration_min=round(seconds / 60, 1) if measured else None,
        words_per_min=max(1, round(words * 60 / seconds)) if measured else None,
        unavailable_reason=None if measured else "没有可计时的有效语音回答",
    )


async def build_practice_report(
    db: AsyncSession, session: InterviewSession, turns: list[InterviewTurn]
) -> PracticeReport:
    old = session.report_json or {}
    score = session.total_score
    if score is None:
        score = int(old.get("overall_score", old.get("total_score", 0)))
    is_demo = bool((session.blueprint_json or {}).get("demo_transcript"))
    history = await compare_sessions(db, session, is_demo=is_demo)
    # Early demo sessions started at zero. All report links use one-based numbers.
    offset = 1 if any(turn.turn_index == 0 for turn in turns) else 0
    numbered_turns = [(turn.turn_index + offset, turn) for turn in turns]
    answers = [_turn_report(number, turn) for number, turn in numbered_turns]
    radar = [
        TopicRadarItem(
            turn_index=t.turn_index,
            topic_key=t.topic_key,
            topic_label=t.topic_label,
            score=t.score,
            target_score=65,
            passed=t.score >= 65,
        )
        for t in answers
    ]
    summary = old.get("summary") or "本次练习已完成。复盘低分考点并用真实项目补充证据。"
    return PracticeReport(
        overall_score=score,
        total_score=score,
        verdict="strong" if score >= 80 else "borderline" if score >= 65 else "needs_focus",
        summary=summary,
        verdict_label=summary[:160],
        previous_score=history.previous_score,
        comparable_sessions=history.prior_count,
        mastery_trend=history.trend,
        general_abilities=_abilities(numbered_turns, history.historical_avg),
        speech_stats=_speech_stats(turns, is_demo=is_demo),
        topic_radar=radar,
        weak_topics=sorted((t for t in radar if t.score < 75), key=lambda t: t.score),
        turn_count=len(turns),
        answered_count=sum(
            bool(t.answer_text) and not (t.evaluation_json or {}).get("skipped") for t in turns
        ),
        is_demo=is_demo,
        memory_updates=[],
        turns=answers,
    )
