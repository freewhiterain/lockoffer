"""Turn model judgements into comparable scores without a second model call."""

import json
from fractions import Fraction
from functools import lru_cache
from typing import Annotated, Any, Literal, TypeVar

from pydantic import BaseModel, Field, create_model

Percent = Annotated[int, Field(ge=0, le=100)]
Band = Literal["无关", "颠倒", "零散", "仅分析", "主干错误", "可行但漏项", "含糊", "完整", "深入"]
BANDS: dict[Band, int] = {
    "无关": 0,
    "颠倒": 10,
    "零散": 30,
    "仅分析": 45,
    "主干错误": 55,
    "可行但漏项": 70,
    "含糊": 80,
    "完整": 90,
    "深入": 100,
}
Credit = Literal["全", "半", "无"]
CREDIT: dict[Credit, int] = {"全": 2, "半": 1, "无": 0}
_Model = TypeVar("_Model", bound=BaseModel)

GRADING_SCALE = (
    "聚合候选人各轮的有效证据，明确更正覆盖旧说法，追问中补齐与初答答全等价。"
    "拒绝补充只停止追问，不能抹掉初答贡献。简短准确不扣分，重复或篇幅不加分。"
    "只按原题必答要求评价，额外知识和替代方案不是缺失项。"
    "有采分表按权重计分，附加项不作为必答或追问理由。"
    "无表按原题完成度选档。若要求解决问题或做决策，先区分两类："
    "仅分析45（只说清现状、原因或原理，未提出任何对策或决策）；"
    "可行但漏项70（已给出具体可行的对策或有依据的决策，仅漏一个并列任务、比较项或边界，即使放弃补充）。"
    "其他情况："
    "深入100（答全且额外给出具体验证、适用边界、反例或取舍分析之一），"
    "完整90（准确答全），含糊80（要点齐全但论据模糊），"
    "主干错误55（至少一步关键分析正确，但方案不可行），零散30（只有术语），"
    "颠倒10（所有核心结论均错，流畅表达、资历和业绩不计分），无关0（仅放弃、跑题）。"
    "65分达标。有表时只按表给分。"
)


@lru_cache(maxsize=32)
def rubric_schema(base: type[_Model], count: int, *fields: str) -> type[_Model]:
    """Expose exact mark counts to the provider without caching any interview data."""
    return create_model(
        f"{base.__name__}_{count}",
        __base__=base,
        **{key: (list[Credit], Field(min_length=count, max_length=count)) for key in fields},
    )


def score_instruction(count: int, fields: str = "score") -> str:
    if not count:
        options = "、".join(BANDS)
        return (
            f"{fields} 必须填写一个中文档名，不写数字。"
            f"合法值仅有「{options}」中的一项。"
            "即使还需追问，也填当前最符合的档名，不能使用判断结论、分值或空值代替。"
        )
    return (
        f"{fields} 必须按 rubric 原顺序给出 {count} 项，每项只填全、半、无。"
        "全表示已满足，半表示只答对其中一部分，无表示缺失或错误。"
        "无论追问还是结算，每个采分项（包括附加项）各占一个位置，不可省略。不要自行求和。"
        f"全未答对时的数组示例：{json.dumps(['无'] * count, ensure_ascii=False)}。"
    )


def resolve_score(marks: Band | list[Credit], rubric: list[dict[str, Any]]) -> int:
    """Convert a band or one ordered mark per criterion to a percentage."""
    if isinstance(marks, str) and not rubric:
        return BANDS[marks]
    if not isinstance(marks, list) or not rubric or len(marks) != len(rubric):
        raise ValueError("one mark per rubric item is required")
    weights = [item["weight"] for item in rubric]
    points = sum(CREDIT[m] * w for m, w in zip(marks, weights, strict=True))
    return round(Fraction(50 * points, sum(weights)))
