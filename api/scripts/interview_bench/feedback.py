"""Narrow, offline review signals for explicit claims in final model advice."""

import re
import unicodedata

from scripts.interview_bench.suite import Group

# Only the frozen transfer funnel has these ground truths. At +5 percentage
# points, 10,000 × .05 × .60 = 300 extra payers vs 8,000 × .05 = 400.
_FUNNEL = (
    "10000人进入结算页",
    "8000人提交订单",
    "4800人支付成功",
    "提高5个百分点",
    "入口人数和另一步的转化率不变",
    "以增加支付人数为目标",
)
_SUBMIT = r"(?:第一步|提交(?:订单)?(?:转化率|率|环节)?)"
_PAY = r"(?:第二步|支付(?:成功)?(?:转化率|率|环节)?)"
_GAIN = re.compile(
    rf"(?:提升|提高|优化|改)?(?:(?P<submit>{_SUBMIT})|{_PAY})"
    r"(?:(?:提高|提升|\+)?5个百分点)?(?:后)?(?:可|会|能)?(?:新增|增加|多|\+)"
    r"(?P<paid>支付(?:人数)?)?(?:为|是)?(?P<count>\d+)人?(?P<pay>支付(?:成功)?)?"
)
_PRIORITY = re.compile(
    rf"(?:因此|所以|应|建议)?优先(?:提高|提升|优化|改善|改进|改|选择)?{_SUBMIT}(?:这一步)?"
)
_SHORTCUT = re.compile(
    r"(?:入口人数(?:和|与|、)提交人数(?:分别)?(?:乘以?|×)5个百分点[,，]?(?:比较|计算)新增支付人数"
    r"|入口人数×前一步转化率×5个百分点(?:核算|计算)新增支付人数)"
)


def _wrong_gain(clause: str) -> bool:
    match = _GAIN.fullmatch(clause)
    if not match:
        return False
    count = match["count"]
    # 500 more submissions is a valid intermediate result. Only check other
    # figures if the model explicitly labels them as paying users.
    if count not in ("300", "400") and not (match["paid"] or match["pay"]):
        return False
    return count != ("300" if match["submit"] else "400")


def _assertions(line: str) -> list[str]:
    """Avoid joining numbers to stage names across clauses or checking alternative scenarios."""
    clauses = []
    for sentence in re.split(r"(?<=[。!?\n])", unicodedata.normalize("NFKC", line)):
        text = "".join(sentence.split())
        if text.endswith("?") or text.startswith(("如果", "若", "假设", "不要", "错误")):
            continue
        lifts = re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)个百分点", text)
        if any(value != "5" for value in lifts):
            continue
        clauses.extend(re.split(r"[,:;。!]", text))
    return clauses


def advice_issues(group: Group, improvements: list[str], hint: str | None) -> list[str]:
    question = "".join(group.question.split())
    if group.id != "product" or not all(term in question for term in _FUNNEL):
        return []
    clauses = [c for line in [*improvements, hint or ""] for c in _assertions(line)]
    issues = []
    if any(_wrong_gain(c) for c in clauses):
        issues.append("建议中新增支付人数疑似有误（提升提交率多300人，提升支付率多400人），待复核")
    if any(_PRIORITY.fullmatch(c) for c in clauses):
        issues.append("建议中优先级疑似有误（应优先提升支付率），待复核")
    if any(_SHORTCUT.search(",".join(_assertions(line))) for line in [*improvements, hint or ""]):
        issues.append("建议可能把新增提交人数直接当作新增支付人数，待复核")
    return issues
