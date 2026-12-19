"""A short, grounded segue for the next prompt. Never reuse evidence for grading."""

import re
from collections.abc import Iterable

from app.models import InterviewTurn

# Repeat only an approved subject already present in the new question and
# the candidate's own reply. Never interpolate their free text into playback.
_TERMS = re.compile(
    r"(?<![A-Za-z0-9_])(?:Redis|MySQL|PostgreSQL|Kafka|Docker|Kubernetes|JavaScript|"
    r"Python|Java|React|Vue|TCP|HTTP|SQL|A/B)(?![A-Za-z0-9_])|"
    r"订单|库存|支付|购物车|消息队列|缓存|索引|用户留存|转化率|用户访谈|用户画像|"
    r"埋点|推荐系统|数据清洗|过拟合|灰度发布|设计系统|可用性测试|需求变更",
    re.IGNORECASE | re.ASCII,
)


def conversation_prompt(turn: InterviewTurn, turns: Iterable[InterviewTurn]) -> str:
    original = turn.question_text
    if any(word in original for word in ("刚才", "之前提到", "上一题", "前面")):
        return original
    terms = list(_TERMS.finditer(original))
    if not terms:
        return original

    recent = [
        row
        for row in turns
        if row.session_id == turn.session_id
        and 0 < turn.turn_index - row.turn_index <= 3
        and row.answer_text
        and row.evaluation_json
        and not row.evaluation_json.get("skipped")
    ]
    for row in sorted(recent, key=lambda r: r.turn_index, reverse=True):
        said = {word.casefold() for word in _TERMS.findall(row.answer_text or "")}
        for match in terms:
            term = match.group()
            if term.casefold() not in said:
                continue
            subject = f" {term} " if term.isascii() else term
            lead = f"刚才你提到了{subject.rstrip()}"
            if match.start() == 0:
                rest = original[match.end() :].lstrip()
                if rest.startswith("的"):
                    return f"{lead}，它{rest}"
                if scene := re.match(r"(系统|流程|服务|模块|场景|环节|链路)[里中][,，]", rest):
                    return f"回到刚才提到的{subject}{scene[1]}，{rest[scene.end() :]}"
            return f"{lead}。{original}"
    return original
