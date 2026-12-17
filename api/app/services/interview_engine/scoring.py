"""Deterministic feedback when a model is unavailable, shared with retry comparisons."""

import re
from typing import Any

from app.services.interview_engine.rubric import usable_rubric

_SENTENCE = re.compile(r"[。！？；\n!?;]+|(?<!\d)\.(?:\s+|$)")
_TERM = re.compile(r"[a-z0-9_+#.-]{2,}|[\u4e00-\u9fff]{2,4}")
_MEASUREMENT = re.compile(r"\d+(?:\.\d+)?\s*(?:%|倍|ms|秒|qps|分钟|小时|次|条|个)", re.I)
_REASON = re.compile(r"(?:因为|由于|如果|为了|当).{4,100}(?:所以|因此|就|则|时|，).{4,}")
_ACTION = re.compile(r"排查|核对|添加|采用|实现|监控|记录|重放|比较|复现|检查|配置|设计|引入")
_VERIFY = re.compile(r"验证|对比|演练|核验|压测|测量|回放|复测|回归|监测")


def _statements(answer: str) -> list[str]:
    # The answer includes follow-ups. Repeating the same sentence adds no evidence.
    sentences = (sentence.strip().casefold() for sentence in _SENTENCE.split(answer))
    return list(dict.fromkeys(sentence for sentence in sentences if sentence))


def _structure(text: str) -> tuple[int, list[str]]:
    size = sum(char.isalnum() for char in text)
    applied = bool(_ACTION.search(text))
    checked = bool(_VERIFY.search(text) or _MEASUREMENT.search(text))
    explained = bool(_REASON.search(text))
    # Structure alone is a weaker signal than a match against the question's rubric.
    score = 25 + min(24, size // 4) + 12 * applied + 12 * explained + 12 * checked
    improvements = []
    if not applied:
        improvements.append("说清你采取的具体动作和判断依据。")
    if not checked:
        improvements.append("补充验证过程或结果，说明方案为什么有效。")
    return score, improvements


def _rubric_hit(statements: list[str], criterion: dict[str, Any]) -> bool:
    point = criterion["point"].casefold()
    detail = str(criterion.get("detail") or "").strip().casefold()
    # Keep a named concept together with its explanation. Otherwise exchanging
    # the definitions of two concepts would still match every word in the answer.
    named = [s for s in statements if point in s]
    if named and not detail:
        return any(sum(c.isalnum() for c in s.replace(point, "")) >= 4 for s in named)
    if named:
        terms = set(_TERM.findall(detail)) - {point}
        return any(_affirmed_term(s, term) for s in named for term in terms)
    # Longer criterion labels often paraphrase the candidate's actual words.
    if re.fullmatch(r"[a-z0-9_+#.-]+", point):
        return False
    terms = set(_TERM.findall(f"{point} {detail}"))
    return any(sum(term in s for term in terms) >= 2 for s in statements)


def _affirmed_term(statement: str, term: str) -> bool:
    # Only reject explicit negations immediately before a matching phrase.
    before, found, _ = statement.partition(term)
    return bool(found) and not before.rstrip().endswith(("不", "不会", "并非", "不是", "没有"))


def _with_rubric(
    statements: list[str], criteria: list[dict[str, Any]], structure: int
) -> tuple[int, list[str], list[str]]:
    matched, missing = [], []
    earned = 0
    for item in criteria:
        if _rubric_hit(statements, item):
            earned += item["weight"]
            matched.append(item["point"])
        else:
            missing.append(item["point"])
    coverage = earned / sum(item["weight"] for item in criteria)
    # A concise, fully grounded explanation can pass without an anecdote or metrics.
    score = round(15 + 60 * coverage + 25 * structure / 85)
    strengths = [f"回答涉及采分点：{'、'.join(matched[:3])}。"] if matched else []
    improvements = [f"建议补充采分点：{point}。" for point in missing[:3]]
    return score, strengths, improvements


def score_answer(
    answer: str,
    *,
    rubric: list[dict[str, Any]] | None = None,
    reference_outline: str | None = None,
) -> tuple[int, dict[str, Any]]:
    statements = _statements(answer)
    score, tips = _structure("。".join(statements))
    criteria = usable_rubric(rubric)
    strengths, improvements = [], []
    if criteria:
        score, strengths, improvements = _with_rubric(statements, criteria, score)
    improvements.extend(tips)
    evaluation: dict[str, Any] = {
        "score": score,
        "strengths": strengths,
        "improvements": improvements or ["进一步说明这个判断的适用边界。"],
        "evidence_quote": answer[:240],
        "skipped": False,
    }
    if reference_outline and reference_outline.strip():
        evaluation["reference_answer"] = reference_outline.strip()
    return score, evaluation
