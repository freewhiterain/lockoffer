"""Generate the same validated practice report for finish, replay and legacy sessions."""

import re
from statistics import mean

from pydantic import Field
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

_PASS_SCORE = 65
_REVIEW_SCORE = 75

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


class PracticeTurnReport(AudioReviewTurnReport):
    # Existing stored reports omit these flags. Replay leaves unset fields absent.
    skipped: bool = False
    provisional: bool = False


class PracticeReport(AudioReviewReport):
    """Retain fields consumed by existing session summaries."""

    total_score: int
    summary: str
    weak_topics: list[TopicRadarItem]
    turn_count: int
    answered_count: int | None = Field(default=None, ge=0)
    has_provisional_grades: bool = False
    turns: list[PracticeTurnReport] = Field(max_length=40)


def _answer_text(turn: InterviewTurn) -> str:
    return (turn.answer_text or "").strip()


def _turn_report(number: int, turn: InterviewTurn) -> PracticeTurnReport:
    evaluation = turn.evaluation_json or {}
    topic = TAXONOMY.get(turn.topic_key)
    answer = _answer_text(turn)
    quote = evaluation.get("evidence_quote") or evaluation.get("quote")
    if not isinstance(quote, str) or quote not in answer or not verify_quote(quote, answer):
        quote = None
    return PracticeTurnReport(
        turn_index=number,
        topic_key=turn.topic_key,
        topic_label=topic.topic_label if topic else turn.topic_key,
        question_text=turn.question_text,
        answer_text=answer or "本题未作答。",
        score=turn.score or 0,
        skipped=not answer or bool(evaluation.get("skipped")),
        provisional=bool(evaluation.get("provisional")),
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
        if topic is None or turn.score is None or not _answer_text(turn):
            continue
        evaluation = turn.evaluation_json or {}
        if evaluation.get("skipped") or evaluation.get("provisional"):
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
        t for t in turns if t.audio_duration_sec and t.audio_duration_sec > 0 and _answer_text(t)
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


def _practice_summary(answered: list[TopicRadarItem], skipped: list[TopicRadarItem]) -> str:
    if not answered:
        if not skipped:
            return "本场没有题目，请重新开始练习。"
        return (
            f"本场跳过了全部 {len(skipped)} 题，暂无完整回答可评估。"
            f"下次先练「{skipped[0].topic_label}」，给出结论后说明理由。"
        )

    lowest = min(answered, key=lambda item: item.score)
    question = f"第 {lowest.turn_index} 题「{lowest.topic_label}」"
    skipped_note = f"跳过的 {len(skipped)} 题按 0 分计入总分。" if skipped else ""
    if lowest.score >= _REVIEW_SCORE:
        result = f"已答题目均达到 {_REVIEW_SCORE} 分，超过 {_PASS_SCORE} 分达标线。"
        if skipped:
            return f"{result}{skipped_note}下次先补练「{skipped[0].topic_label}」。"
        return f"{result}下次新建练习时，围绕{question}换个场景，看看原来的判断是否仍然成立。"

    outcome = "已达标" if lowest.passed else "未达标"
    action = "举例说明判断依据" if lowest.passed else "对照参考思路补全要点"
    return (
        f"{question}得 {lowest.score} 分，{outcome}。"
        f"单题 {_PASS_SCORE} 分达标，低于 {_REVIEW_SCORE} 分建议复习。"
        f"重答时{action}。{skipped_note}"
    )


async def build_practice_report(
    db: AsyncSession, session: InterviewSession, turns: list[InterviewTurn]
) -> PracticeReport:
    old = session.report_json or {}
    score = session.total_score
    if score is None:
        score = int(old.get("overall_score", old.get("total_score", 0)))
    is_demo = bool((session.blueprint_json or {}).get("demo_transcript"))
    # Early demo sessions started at zero. All report links use one-based numbers.
    offset = 1 if any(turn.turn_index == 0 for turn in turns) else 0
    numbered_turns = [(turn.turn_index + offset, turn) for turn in turns]
    answers = [_turn_report(number, turn) for number, turn in numbered_turns]
    estimates = {item.turn_index for item in answers if item.provisional}
    radar = [
        TopicRadarItem(
            turn_index=t.turn_index,
            topic_key=t.topic_key,
            topic_label=t.topic_label,
            score=t.score,
            target_score=_PASS_SCORE,
            passed=t.score >= _PASS_SCORE,
        )
        for t in answers
    ]
    answered, skipped = [], []
    for item, answer in zip(radar, answers, strict=True):
        if answer.skipped:
            skipped.append(item)
        else:
            answered.append(item)

    # Missing turns on an older summary do not prove the user skipped the session.
    answered_count = len(answered) if turns or not old else old.get("answered_count")
    provisional = bool(estimates) or old.get("has_provisional_grades") is True
    history = await compare_sessions(
        db, session, is_demo=is_demo, provisional=provisional, answered_count=answered_count
    )

    # Keep the original summary and topic selection when replaying legacy reports.
    if session.is_mock and not old:
        candidates = [item for item in answered if item.turn_index not in estimates]
        summary = (
            f"本场有 {len(estimates)} 题未取得完整评分，采用估分，总分仅供参考。"
            "估分题不计入个人掌握度和错题本，本场不参与趋势比较。"
            if estimates
            else _practice_summary(answered, skipped)
        )
    else:
        summary = old.get("summary") or "本次练习已完成。复盘低分考点并用真实项目补充证据。"
        candidates = radar
    return PracticeReport(
        has_provisional_grades=provisional,
        overall_score=score,
        total_score=score,
        verdict="strong"
        if score >= 80
        else "borderline"
        if score >= _PASS_SCORE
        else "needs_focus",
        summary=summary,
        verdict_label=summary[:160],
        previous_score=history.previous_score,
        comparable_sessions=history.prior_count,
        mastery_trend=history.trend,
        general_abilities=_abilities(numbered_turns, history.historical_avg),
        speech_stats=_speech_stats(turns, is_demo=is_demo),
        topic_radar=radar,
        weak_topics=sorted(
            (t for t in candidates if t.score < _REVIEW_SCORE), key=lambda t: t.score
        ),
        turn_count=len(turns),
        answered_count=answered_count,
        is_demo=is_demo,
        memory_updates=[],
        turns=answers,
    )
