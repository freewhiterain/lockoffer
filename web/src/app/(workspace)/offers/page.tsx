"use client";

import { Award, Plus, Scale, Sparkles, Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import React, { useCallback, useEffect, useState } from "react";

import { ApiError, apiRequest } from "@/lib/api";
import { loadAuthSession } from "@/lib/auth";

interface OfferRow {
  id: string;
  company: string;
  role: string;
  city: string;
  base_monthly_k: number;
  months: number;
  sign_on_k: number;
  equity_annual_k: number;
  growth_score: number;
  wlb_score: number;
  team_score: number;
  brand_score: number;
  notes: string;
  annual_cash_k: number;
  first_year_total_k: number;
  compensation_score: number;
  weighted_score: number;
}

interface OfferWeights {
  compensation: number;
  growth: number;
  wlb: number;
  team: number;
  brand: number;
}

interface OfferAiResult {
  recommended_company: string;
  summary: string;
  tradeoffs: string[];
  negotiation_tips: string[];
  used_fallback?: boolean;
}

const DEFAULT_WEIGHTS: OfferWeights = {
  compensation: 35,
  growth: 25,
  wlb: 20,
  team: 10,
  brand: 10,
};

export default function OffersPage() {
  const router = useRouter();
  const [token, setToken] = useState<string | null>(null);
  const [items, setItems] = useState<OfferRow[]>([]);
  const [weights, setWeights] = useState<OfferWeights>(DEFAULT_WEIGHTS);
  const [aiAdvice, setAiAdvice] = useState<OfferAiResult | null>(null);
  const [aiBusy, setAiBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [company, setCompany] = useState("");
  const [role, setRole] = useState("");
  const [city, setCity] = useState("上海");
  const [baseK, setBaseK] = useState("28");
  const [months, setMonths] = useState("15");
  const [signOnK, setSignOnK] = useState("20");
  const [equityK, setEquityK] = useState("60");
  const [growth, setGrowth] = useState(85);
  const [wlb, setWlb] = useState(72);
  const [team, setTeam] = useState(82);
  const [brand, setBrand] = useState(88);
  const [notes, setNotes] = useState("");

  const loadOffers = useCallback(async (accessToken: string) => {
    try {
      const data = await apiRequest<{ items: OfferRow[]; weights: OfferWeights }>("/offers", {
        accessToken,
      });
      setItems(data.items);
      setWeights(data.weights);
      setError(null);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "Offer 数据加载失败");
    }
  }, []);

  useEffect(() => {
    const session = loadAuthSession();
    if (!session) {
      router.replace("/login");
      return;
    }
    setToken(session.access_token);
    void loadOffers(session.access_token);
  }, [loadOffers, router]);

  async function addOffer(event: React.FormEvent) {
    event.preventDefault();
    if (!token || saving || !company.trim() || !role.trim()) return;
    setSaving(true);
    setError(null);
    try {
      await apiRequest("/offers", {
        method: "POST",
        accessToken: token,
        body: JSON.stringify({
          company: company.trim(),
          role: role.trim(),
          city: city.trim() || "上海",
          base_monthly_k: Number(baseK) || 0,
          months: Number(months) || 12,
          sign_on_k: Number(signOnK) || 0,
          equity_annual_k: Number(equityK) || 0,
          growth_score: growth,
          wlb_score: wlb,
          team_score: team,
          brand_score: brand,
          notes: notes.trim(),
        }),
      });
      setCompany("");
      setRole("");
      setNotes("");
      await loadOffers(token);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "添加 Offer 失败");
    } finally {
      setSaving(false);
    }
  }

  async function seedSampleOffers() {
    if (!token || saving) return;
    setSaving(true);
    setError(null);
    try {
      const samples = [
        {
          company: "字节跳动",
          role: "后端研发工程师",
          city: "上海",
          base_monthly_k: 30,
          months: 15,
          sign_on_k: 30,
          equity_annual_k: 80,
          growth_score: 92,
          wlb_score: 64,
          team_score: 86,
          brand_score: 94,
          notes: "核心交易履约团队，高并发技术成长极快，节奏较紧凑。",
        },
        {
          company: "蚂蚁集团",
          role: "AI Agent 研发工程师",
          city: "杭州",
          base_monthly_k: 27,
          months: 16,
          sign_on_k: 20,
          equity_annual_k: 65,
          growth_score: 88,
          wlb_score: 78,
          team_score: 85,
          brand_score: 90,
          notes: "金融大模型与检索平台，团队氛围稳健，工作节奏更平衡。",
        },
      ];
      for (const sample of samples) {
        await apiRequest("/offers", {
          method: "POST",
          accessToken: token,
          body: JSON.stringify(sample),
        });
      }
      await loadOffers(token);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "载入示例失败");
    } finally {
      setSaving(false);
    }
  }

  async function updateWeights(next: OfferWeights) {
    setWeights(next);
    if (!token) return;
    try {
      const data = await apiRequest<{ items: OfferRow[]; weights: OfferWeights }>("/offers/weights", {
        method: "PUT",
        accessToken: token,
        body: JSON.stringify(next),
      });
      setItems(data.items);
    } catch {
      // Keep local preview responsive
    }
  }

  async function removeOffer(id: string) {
    if (!token) return;
    await apiRequest(`/offers/${id}`, { method: "DELETE", accessToken: token });
    setAiAdvice(null);
    await loadOffers(token);
  }

  async function runAiCompare() {
    if (!token || aiBusy) return;
    setAiBusy(true);
    setError(null);
    try {
      const result = await apiRequest<OfferAiResult>("/offers/compare-ai", {
        method: "POST",
        accessToken: token,
        body: JSON.stringify({ weights }),
      });
      setAiAdvice(result);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "AI 决策分析失败");
    } finally {
      setAiBusy(false);
    }
  }

  return (
    <div className="studio-page">
      <header className="studio-page-header">
        <div>
          <p className="workspace-eyebrow">OFFER DECISION STUDIO</p>
          <h1>Offer 对比决策台</h1>
          <p className="studio-page-subtitle">
            拆解首年总包、现金流与长期成长，按你的真实权重算出推荐排序，并一键生成谈薪策略。
          </p>
        </div>
        <div className="studio-header-actions">
          {items.length === 0 && (
            <button
              className="button button-quiet"
              type="button"
              disabled={saving}
              onClick={() => void seedSampleOffers()}
            >
              <Scale size={15} /> 载入 2 个示例 Offer
            </button>
          )}
          <button
            className="button button-primary"
            type="button"
            disabled={items.length < 2 || aiBusy}
            onClick={() => void runAiCompare()}
          >
            <Sparkles size={15} />
            {aiBusy ? "DeepSeek 正在权衡分析…" : "AI 综合权衡与谈薪建议"}
          </button>
        </div>
      </header>

      {error && (
        <div className="studio-alert is-danger" role="alert">
          {error}
        </div>
      )}

      {aiAdvice && (
        <section className="offer-ai-banner">
          <div className="offer-ai-head">
            <span className="studio-badge is-mastered">
              <Award size={13} /> 综合推荐：{aiAdvice.recommended_company}
            </span>
          </div>
          <p className="offer-ai-summary">{aiAdvice.summary}</p>
          <div className="offer-ai-cols">
            <div className="offer-ai-subcard">
              <h3>关键取舍点</h3>
              <ul>
                {aiAdvice.tradeoffs.map((tip, idx) => (
                  <li key={idx}>{tip}</li>
                ))}
              </ul>
            </div>
            <div className="offer-ai-subcard">
              <h3>理性谈薪话术</h3>
              <ul>
                {aiAdvice.negotiation_tips.map((tip, idx) => (
                  <li key={idx}>{tip}</li>
                ))}
              </ul>
            </div>
          </div>
        </section>
      )}

      <div className="offers-grid-layout">
        <section className="studio-card">
          <div className="studio-card-head">
            <div>
              <p className="workspace-eyebrow">WEIGHTED RANKING</p>
              <h2>候选 Offer 对比矩阵</h2>
            </div>
          </div>

          <div className="offer-weights-bar">
            {(
              [
                ["compensation", "总包权重"],
                ["growth", "成长权重"],
                ["wlb", "WLB 权重"],
                ["team", "团队权重"],
                ["brand", "平台权重"],
              ] as const
            ).map(([key, label]) => (
              <label key={key}>
                <span>
                  {label} <b className="mono">{weights[key]}</b>
                </span>
                <input
                  type="range"
                  min={0}
                  max={60}
                  step={5}
                  value={weights[key]}
                  onChange={(e) =>
                    void updateWeights({ ...weights, [key]: Number(e.target.value) })
                  }
                />
              </label>
            ))}
          </div>

          {items.length > 0 ? (
            <div className="offer-cards-grid">
              {items.map((item, index) => (
                <article
                  className={index === 0 ? "offer-compare-card is-top" : "offer-compare-card"}
                  key={item.id}
                >
                  <div className="offer-card-top">
                    <div>
                      <span className="studio-badge is-brand">#{index + 1} · {item.city}</span>
                      <h3>{item.company}</h3>
                      <p>{item.role}</p>
                    </div>
                    <div className="offer-weighted-score">
                      <strong>{item.weighted_score}</strong>
                      <span>加权分</span>
                    </div>
                  </div>
                  <div className="offer-comp-strip">
                    <div>
                      <span>首年总包</span>
                      <strong className="mono">¥{item.first_year_total_k}k</strong>
                    </div>
                    <div>
                      <span>年度现金</span>
                      <strong className="mono">¥{item.annual_cash_k}k</strong>
                    </div>
                    <div>
                      <span>Base × 月数</span>
                      <strong className="mono">
                        {item.base_monthly_k}k × {item.months}
                      </strong>
                    </div>
                  </div>
                  <div className="offer-dim-bars">
                    {(
                      [
                        ["成长空间", item.growth_score],
                        ["WLB 节奏", item.wlb_score],
                        ["团队氛围", item.team_score],
                        ["平台背书", item.brand_score],
                      ] as const
                    ).map(([label, score]) => (
                      <div className="offer-dim-bar-item" key={label}>
                        <div className="offer-dim-bar-head">
                          <span>{label}</span>
                          <b>{score}</b>
                        </div>
                        <div className="offer-dim-bar-track">
                          <span style={{ width: `${Math.max(0, Math.min(100, score))}%` }} />
                        </div>
                      </div>
                    ))}
                  </div>
                  {item.notes && <p className="offer-note-text">{item.notes}</p>}
                  <button
                    className="studio-icon-danger"
                    type="button"
                    onClick={() => void removeOffer(item.id)}
                  >
                    <Trash2 size={14} /> 移除
                  </button>
                </article>
              ))}
            </div>
          ) : (
            <div className="studio-empty">
              <p>还没有录入 Offer。你可以在右侧新增，或点击右上角「载入 2 个示例 Offer」立刻体验。</p>
            </div>
          )}
        </section>

        <section className="studio-card">
          <div className="studio-card-head">
            <div>
              <p className="workspace-eyebrow">ADD OFFER</p>
              <h2>录入新 Offer</h2>
            </div>
          </div>
          <form className="studio-form" onSubmit={(e) => void addOffer(e)}>
            <div className="studio-field-row">
              <label className="studio-field">
                <span>公司名称</span>
                <input
                  value={company}
                  onChange={(e) => setCompany(e.target.value)}
                  placeholder="如：字节跳动"
                  required
                />
              </label>
              <label className="studio-field">
                <span>岗位</span>
                <input
                  value={role}
                  onChange={(e) => setRole(e.target.value)}
                  placeholder="如：后端研发"
                  required
                />
              </label>
            </div>
            <div className="studio-field-row">
              <label className="studio-field">
                <span>城市</span>
                <input value={city} onChange={(e) => setCity(e.target.value)} />
              </label>
              <label className="studio-field">
                <span>月薪 Base (k)</span>
                <input type="number" step="0.5" value={baseK} onChange={(e) => setBaseK(e.target.value)} />
              </label>
            </div>
            <div className="studio-field-row">
              <label className="studio-field">
                <span>年薪月数</span>
                <input type="number" step="0.5" value={months} onChange={(e) => setMonths(e.target.value)} />
              </label>
              <label className="studio-field">
                <span>签字费 (k)</span>
                <input type="number" value={signOnK} onChange={(e) => setSignOnK(e.target.value)} />
              </label>
            </div>
            <label className="studio-field">
              <span>年化股票 / 期权 (k)</span>
              <input type="number" value={equityK} onChange={(e) => setEquityK(e.target.value)} />
            </label>
            <div className="studio-field-row">
              <label className="studio-field">
                <span>成长评分 ({growth})</span>
                <input type="range" min={20} max={100} value={growth} onChange={(e) => setGrowth(Number(e.target.value))} />
              </label>
              <label className="studio-field">
                <span>WLB 评分 ({wlb})</span>
                <input type="range" min={20} max={100} value={wlb} onChange={(e) => setWlb(Number(e.target.value))} />
              </label>
            </div>
            <div className="studio-field-row">
              <label className="studio-field">
                <span>团队氛围 ({team})</span>
                <input type="range" min={20} max={100} value={team} onChange={(e) => setTeam(Number(e.target.value))} />
              </label>
              <label className="studio-field">
                <span>平台背书 ({brand})</span>
                <input type="range" min={20} max={100} value={brand} onChange={(e) => setBrand(Number(e.target.value))} />
              </label>
            </div>
            <label className="studio-field">
              <span>备注（业务前景/加班情况）</span>
              <textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
            </label>
            <button className="button button-primary" type="submit" disabled={saving}>
              <Plus size={15} /> {saving ? "保存中…" : "加入对比矩阵"}
            </button>
          </form>
        </section>
      </div>
    </div>
  );
}
