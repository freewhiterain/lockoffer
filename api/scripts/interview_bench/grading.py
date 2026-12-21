"""Exercise the same structured evaluator and follow-up guards as interview sessions."""

from __future__ import annotations

import json
import re
import time
import unicodedata
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, NonNegativeInt, ValidationError

from app.providers.llm import LLMProvider, StructuredOutputError
from app.services.interview_engine.evaluation import (
    contains_followup_hint,
    evaluate_answer_with_llm,
    grounded_strengths,
)
from scripts.interview_bench.feedback import advice_issues
from scripts.interview_bench.suite import Case, Group, Score


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    score: Score | None = None
    followups: list[str] = []
    replies: list[str] = []
    strengths: list[str] = []
    quotes: list[str] = []
    improvements: list[str] = []
    review_hint: str | None = None
    issues: list[str] = []
    error: str | None = None
    latencies_ms: list[NonNegativeInt] = []
    calls: list[dict[str, NonNegativeInt | str]] = []

    def row(self, group: Group, case: Case, run: int) -> dict[str, Any]:
        return dict(
            key=f"{group.id}/{case.id}",
            run=run,
            role=group.role,
            question=group.question,
            answer=case.answer,
            min_score=case.min_score,
            max_score=case.max_score,
            expect_followup=case.expected_turns,
            reason=case.reason,
            **self.model_dump(),
        )


def _feedback(obs: Observation, answer: str) -> None:
    if obs.score is None:
        raise ValueError("missing score")
    kept = grounded_strengths(answer, obs.score, obs.strengths, obs.quotes)
    if len(kept) != len(obs.strengths) or len(kept) != len(obs.quotes):
        obs.issues.append("优点或引文未通过原话校验")
    if obs.score >= 75 and not kept:
        obs.issues.append("高分缺少有效引文")
    if obs.score < 75 and not any(line.strip() for line in obs.improvements):
        obs.issues.append("低分缺少模型改进建议")


# Alias a complete phrase to a target in the current turn only. In particular,
# "被拒后" alone could be asking about the UI, not the resulting storage state.
_STORAGE = r"(?:键|桶|存储|后端|服务端)[下里中]?"
_ABSENT_OBJECT = (
    r"(?:没有|找不到|查不到|未找到)(?:这个|该|对应的?)?(?:文件|对象)[吗呢]?(?:[?。!]|$)"
)
_EQUIVALENTS = {
    "仍不存在": re.compile(
        rf"{_STORAGE}(?:仍然?|依然|依旧){_ABSENT_OBJECT}"
        rf"|(?:被拒|遭拒)之?后,?[^,。;!?]{{0,24}}{_STORAGE}(?:确实)?{_ABSENT_OBJECT}"
    ),
    "标题不同": re.compile(r"标题[与和跟](?:本次|这次|已建工单)(?:的?标题)?(?:不同|不一致|不相同)"),
    "同时收到": re.compile(r"同时(?:首次|第一次)收到"),
    "投稿": re.compile(
        r"纸质?稿件?(?:可以?)?送到编辑部[”’」』\"]?(?:这(?:一项|句话|句|项))?,?"
        r"(?:按定稿)?(?:应该|应|要|需要)?(?:改成|改为|如何改|怎么改|如何修改|怎么修改)"
    ),
}


def _normalized(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def _storage_result_prompt(text: str) -> bool:
    # The first reply already checked the initial state. A timing word alone
    # doesn't distinguish a question about a UI error from a storage assertion.
    phases = re.split(
        r"(?:被拒绝?|拒绝|遭拒|上传(?:结束|完成)?|请求(?:完成|结束)?|失败)(?:之?后|时)", text
    )
    target = phases[-1]
    if re.search(r"(?:上传|请求|提交)之?前", target):
        # A contrastive question can explicitly challenge a pre-check. Only
        # consider the separate clause asking about the resulting storage state.
        if len(phases) == 1:
            return False
        clauses = re.split(r"[,。;!?]", target)
        return any(
            re.search(
                r"(?:确认|确定|保证|证明|判断).{0,12}(?:桶|存储|对象键).{0,8}(?:残留|留下|写入|不存在)",
                clause,
            )
            and not re.search(r"(?:上传|请求|提交)之?前", clause)
            for clause in clauses[1:]
        )
    return bool(
        re.search(
            r"存储|桶|对象|残留|落盘|写入|留存|仍然?不存在|键下|生成文件|留下|再查.{0,8}键",
            target,
        )
    )


def targets_gap(question: str, case: Case, step: int) -> bool:
    text = _normalized(question)
    targets = case.targets if step == 0 else case.second_targets
    if step == 1 and "仍不存在" in targets and not _storage_result_prompt(text):
        return False
    return any(_normalized(term) in text for term in targets) or any(
        pattern.search(text) for term, pattern in _EQUIVALENTS.items() if term in targets
    )


def review(obs: Observation, case: Case, group: Group) -> None:
    """Recompute all individual checks identically in live runs and offline replays."""
    obs.issues.clear()
    if obs.error == "NotRun":
        obs.issues.append("服务拒绝请求，后续样本未运行")
        return
    if obs.error:
        obs.issues.append("未取得有效终分")
    else:
        _feedback(obs, "\n".join([case.answer, *obs.replies]))
        obs.issues.extend(advice_issues(group, obs.improvements, obs.review_hint))
        if not case.min_score <= obs.score <= case.max_score:
            obs.issues.append("终分超出预期区间")
    if len(obs.followups) != case.expected_turns:
        obs.issues.append("追问次数不符")
    # A previous recording may contain questions the current guard would reject.
    if any(contains_followup_hint(q) for q in obs.followups):
        obs.issues.append("追问包含答案提示")
    for step, question in enumerate(obs.followups[: case.expected_turns]):
        reply = case.reply if step == 0 else case.second_reply
        if not targets_gap(question, case, step):
            obs.issues.append(f"第 {step + 1} 次追问未命中缺口关键词，待复核")
        elif reply and (step >= len(obs.replies) or obs.replies[step] != reply):
            # Rechecking an old miss cannot retroactively supply the scripted answer.
            obs.issues.append(f"第 {step + 1} 次追问命中缺口，但未使用预设补答，待复核")


async def _exchange(provider: LLMProvider, group: Group, case: Case, obs: Observation) -> None:
    history = []
    latest = case.answer
    while True:
        start = time.perf_counter()
        try:
            result = await evaluate_answer_with_llm(
                llm_provider=provider,
                question_text=group.question,
                answer_text=case.answer,
                rubric=[item.model_dump() for item in group.rubric],
                followups=history,
            )
        finally:
            obs.latencies_ms.append(round((time.perf_counter() - start) * 1000))
        if not result.needs_followup:
            obs.score = result.score
            obs.quotes = result.strength_quotes
            obs.strengths = result.strengths
            obs.improvements = [line for line in result.improvements if line.strip()]
            obs.review_hint = result.review_hint
            return
        question = result.next_question([group.question, *obs.followups], latest)
        if not question:
            # Production marks these grades provisional. Never evaluate an interim score.
            obs.error = "RejectedFollowup"
            return
        # A scripted correction must not rescue an unrelated question.
        reply = case.second_reply if history else case.reply
        latest = reply if reply and targets_gap(question, case, len(history)) else "我不知道。"
        obs.followups.append(question)
        obs.replies.append(latest)
        history.append({"question": question, "answer": latest})


_FEEDBACK_ERRORS = {
    "assessed_requirement": "InvalidRequirement",
    "finding": "InvalidFinding",
    "missing_point": "InvalidGap",
    "needs_followup": "InvalidFollowupDecision",
    "followup_question": "InvalidFollowupQuestion",
    "evidence": "InvalidEvidence",
    "improvements": "InvalidImprovements",
    "review_hint": "InvalidReviewHint",
}


def _failure_code(exc: StructuredOutputError) -> str:
    """Record a safe category, never the provider response, input or unknown field names."""
    cause = exc.__cause__
    if isinstance(cause, json.JSONDecodeError):
        return "InvalidJSON"
    if not isinstance(cause, ValidationError):
        return "StructuredOutputError"
    errors = cause.errors(include_input=False, include_context=False, include_url=False)
    for error in errors:
        if error["loc"] == ("score",) and error["type"] in {"too_short", "too_long"}:
            return "RubricLengthMismatch"
    if any(error["loc"][:1] == ("score",) for error in errors):
        return "InvalidGrade"
    for error in errors:
        location = error["loc"]
        if location and location[0] in _FEEDBACK_ERRORS:
            return _FEEDBACK_ERRORS[location[0]]
    return "InvalidFeedback"


async def grade(provider: LLMProvider, group: Group, case: Case) -> Observation:
    obs = Observation()
    try:
        await _exchange(provider, group, case, obs)
    except StructuredOutputError as exc:
        obs.error = _failure_code(exc)
    except httpx.HTTPStatusError as exc:
        obs.error = f"HTTP {exc.response.status_code}"
    except (TimeoutError, httpx.HTTPError, ValueError) as exc:
        # Never include request headers, credentials or upstream error bodies.
        obs.error = type(exc).__name__
    review(obs, case, group)
    return obs
