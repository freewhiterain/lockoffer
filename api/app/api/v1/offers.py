from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.v1.auth import CurrentUser, Database
from app.core.config import get_settings
from app.core.responses import APIError, success_response
from app.providers.llm import resolve_user_llm

router = APIRouter()
_OFFERS_KEY = "__lockoffer_offers"


class OfferItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company: str = Field(min_length=1, max_length=100)
    role: str = Field(min_length=1, max_length=100)
    city: str = Field(default="上海", max_length=40)
    base_monthly_k: float = Field(ge=0.0, le=500.0)
    months: float = Field(default=15.0, ge=12.0, le=30.0)
    sign_on_k: float = Field(default=0.0, ge=0.0, le=2000.0)
    equity_annual_k: float = Field(default=0.0, ge=0.0, le=5000.0)
    growth_score: int = Field(default=80, ge=0, le=100)
    wlb_score: int = Field(default=75, ge=0, le=100)
    team_score: int = Field(default=80, ge=0, le=100)
    brand_score: int = Field(default=80, ge=0, le=100)
    notes: str = Field(default="", max_length=500)


class OfferWeights(BaseModel):
    model_config = ConfigDict(extra="forbid")

    compensation: int = Field(default=35, ge=0, le=100)
    growth: int = Field(default=25, ge=0, le=100)
    wlb: int = Field(default=20, ge=0, le=100)
    team: int = Field(default=10, ge=0, le=100)
    brand: int = Field(default=10, ge=0, le=100)


class OfferAiCompareBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weights: OfferWeights = Field(default_factory=OfferWeights)
    priority_note: str = Field(default="", max_length=400)


class OfferAiAdvice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recommended_company: str = Field(min_length=1, max_length=120)
    summary: str = Field(min_length=10, max_length=800)
    tradeoffs: list[str] = Field(min_length=1, max_length=6)
    negotiation_tips: list[str] = Field(min_length=1, max_length=5)


def _read_offers_blob(user) -> tuple[list[dict[str, Any]], dict[str, int]]:
    prefs = user.preferences if isinstance(user.preferences, dict) else {}
    raw = prefs.get(_OFFERS_KEY)
    if not isinstance(raw, dict):
        return [], OfferWeights().model_dump()
    items = raw.get("items")
    weights = raw.get("weights")
    valid_items = (
        [item for item in items if isinstance(item, dict)]
        if isinstance(items, list)
        else []
    )
    try:
        valid_weights = OfferWeights.model_validate(weights or {}).model_dump()
    except ValueError:
        valid_weights = OfferWeights().model_dump()
    return valid_items, valid_weights


def _write_offers_blob(user, items: list[dict[str, Any]], weights: dict[str, int]) -> None:
    prefs = dict(user.preferences) if isinstance(user.preferences, dict) else {}
    prefs[_OFFERS_KEY] = {"items": items, "weights": weights}
    user.preferences = prefs


def _enrich_offers(items: list[dict[str, Any]], weights: dict[str, int]) -> list[dict[str, Any]]:
    totals = [
        round(
            float(item.get("base_monthly_k", 0)) * float(item.get("months", 12))
            + float(item.get("equity_annual_k", 0))
            + float(item.get("sign_on_k", 0)),
            1,
        )
        for item in items
    ]
    max_total = max(totals) if totals and max(totals) > 0 else 1.0
    total_w = max(1, sum(weights.values()))

    enriched = []
    for item, first_year_k in zip(items, totals, strict=True):
        cash_k = round(float(item.get("base_monthly_k", 0)) * float(item.get("months", 12)), 1)
        comp_score = round(min(100.0, (first_year_k / max_total) * 100.0), 1)
        weighted_score = round(
            (
                comp_score * weights.get("compensation", 35)
                + float(item.get("growth_score", 80)) * weights.get("growth", 25)
                + float(item.get("wlb_score", 75)) * weights.get("wlb", 20)
                + float(item.get("team_score", 80)) * weights.get("team", 10)
                + float(item.get("brand_score", 80)) * weights.get("brand", 10)
            )
            / total_w,
            1,
        )
        enriched.append(
            {
                **item,
                "annual_cash_k": cash_k,
                "first_year_total_k": first_year_k,
                "compensation_score": comp_score,
                "weighted_score": weighted_score,
            }
        )
    enriched.sort(key=lambda row: row["weighted_score"], reverse=True)
    return enriched


@router.get("")
async def list_offers(request: Request, user: CurrentUser) -> dict[str, Any]:
    items, weights = _read_offers_blob(user)
    return success_response(
        {"items": _enrich_offers(items, weights), "weights": weights},
        request_id=request.state.request_id,
    )


@router.post("", status_code=201)
async def create_offer(
    body: OfferItemInput,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    items, weights = _read_offers_blob(user)
    new_item = {
        "id": str(uuid4()),
        **body.model_dump(),
        "created_at": datetime.now(UTC).isoformat(),
    }
    items.append(new_item)
    _write_offers_blob(user, items, weights)
    await db.commit()
    enriched = _enrich_offers(items, weights)
    created = next((row for row in enriched if row["id"] == new_item["id"]), enriched[0])
    return success_response(created, request_id=request.state.request_id)


@router.put("/weights")
async def update_offer_weights(
    body: OfferWeights,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    items, _ = _read_offers_blob(user)
    weights = body.model_dump()
    _write_offers_blob(user, items, weights)
    await db.commit()
    return success_response(
        {"items": _enrich_offers(items, weights), "weights": weights},
        request_id=request.state.request_id,
    )


@router.delete("/{offer_id}")
async def delete_offer(
    offer_id: str,
    request: Request,
    user: CurrentUser,
    db: Database,
) -> dict[str, Any]:
    items, weights = _read_offers_blob(user)
    remaining = [item for item in items if item.get("id") != offer_id]
    if len(remaining) == len(items):
        raise APIError(404, 40401, "Offer 记录不存在")
    _write_offers_blob(user, remaining, weights)
    await db.commit()
    return success_response({"deleted": True}, request_id=request.state.request_id)


@router.post("/compare-ai")
async def compare_offers_with_ai(
    body: OfferAiCompareBody,
    request: Request,
    user: CurrentUser,
) -> dict[str, Any]:
    items, _ = _read_offers_blob(user)
    if len(items) < 2:
        raise APIError(400, 40001, "至少需要录入 2 个 Offer 才能进行 AI 对比决策")
    weights = body.weights.model_dump()
    enriched = _enrich_offers(items, weights)
    settings = get_settings()
    resolved = resolve_user_llm(user, settings)
    if settings.llm_provider == "mock" and resolved.profile_id == "default":
        top = enriched[0]
        runner = enriched[1]
        return success_response(
            {
                "recommended_company": f"{top['company']} · {top['role']}",
                "summary": (
                    f"按当前权重测算，{top['company']} 综合得分 {top['weighted_score']} 分领先 "
                    f"{runner['company']}（{runner['weighted_score']} 分），"
                    f"首年总包约 {top['first_year_total_k']}k。"
                ),
                "tradeoffs": [
                    f"{top['company']} 综合匹配最高，但需重点确认年终月数与股票归属节奏。",
                    (
                        f"{runner['company']} 在 WLB（{runner['wlb_score']}）或团队维度各有特点，"
                        "建议结合 3 年跳槽溢价评估。"
                    ),
                ],
                "negotiation_tips": [
                    (
                        f"可拿 {runner['company']} 的首年总包（{runner['first_year_total_k']}k）"
                        f"作为理性锚点与 {top['company']} HR 沟通 Base 或签字费。"
                    ),
                    "谈薪前先确认固定薪资占比、绩效中位数以及试用期是否打折。",
                ],
                "used_fallback": True,
            },
            request_id=request.state.request_id,
        )

    provider = resolved.provider
    summary_lines = [
        (
            f"- {row['company']} / {row['role']} ({row['city']}): "
            f"Base {row['base_monthly_k']}k × {row['months']}月, 签字费 {row['sign_on_k']}k, "
            f"年化股票 {row['equity_annual_k']}k, 首年总包 {row['first_year_total_k']}k, "
            f"成长 {row['growth_score']}, WLB {row['wlb_score']}, 团队 {row['team_score']}, "
            f"平台 {row['brand_score']}, 加权分 {row['weighted_score']}。"
            f"备注：{row.get('notes', '')}"
        )
        for row in enriched
    ]
    try:
        advice = await provider.complete_structured(
            [
                {
                    "role": "system",
                    "content": (
                        "你是一名冷静客观的资深职业规划与谈薪顾问。"
                        "请基于用户提供的多个 Offer 数据与偏好权重，"
                        "给出清晰的推荐结论、关键取舍点与切实可行的谈薪策略。"
                        "严禁编造未提供的福利数字。"
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"权重设置：{weights}\n"
                        f"用户补充关注：{body.priority_note or '平衡总包、长期成长与WLB'}\n"
                        "Offer 列表：\n" + "\n".join(summary_lines)
                    ),
                },
            ],
            response_model=OfferAiAdvice,
            model=resolved.model_strong,
            temperature=0.25,
        )
        return success_response(
            {**advice.model_dump(), "used_fallback": False},
            request_id=request.state.request_id,
        )
    except Exception:
        top = enriched[0]
        return success_response(
            {
                "recommended_company": f"{top['company']} · {top['role']}",
                "summary": (
                    f"按当前权重计算，{top['company']} 以 {top['weighted_score']} 分暂居第一，"
                    f"首年总包约 {top['first_year_total_k']}k。"
                ),
                "tradeoffs": ["建议核实年终绩效分布、加班强度与核心业务归属，再做最终拍板。"],
                "negotiation_tips": ["用另一份竞品 Offer 的总包结构礼貌争取 Base 或签字费提升。"],
                "used_fallback": True,
            },
            request_id=request.state.request_id,
        )
