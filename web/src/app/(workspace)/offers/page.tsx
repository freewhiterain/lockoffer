"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { apiRequest } from "@/lib/api";
import type { OfferItem, OfferWeights } from "@/lib/types";
import CircleBadge from "@/components/ui/CircleBadge";
import MarkdownContent from "@/components/ui/MarkdownContent";
import { Button, EmptyState, Spinner, StatusAlert } from "@/components/ui/Primitives";
import { BarChart3, Sparkles, Trash2 } from "lucide-react";

type FormState = { company: string; role: string; city: string; base_monthly_k: number; months: number; sign_on_k: number; equity_annual_k: number; growth_score: number; wlb_score: number; team_score: number; brand_score: number; notes: string };
const DEFAULT_WEIGHTS: OfferWeights = { compensation: 35, growth: 25, wlb: 20, team: 10, brand: 10 };
const WEIGHT_FIELDS: Array<{ key: keyof OfferWeights; label: string; color: string }> = [
  { key: "compensation", label: "总包", color: "accent-teal-700" }, { key: "growth", label: "成长", color: "accent-emerald-600" }, { key: "wlb", label: "WLB", color: "accent-sky-700" }, { key: "team", label: "团队", color: "accent-indigo-600" }, { key: "brand", label: "平台", color: "accent-amber-600" },
];
const SCORE_FIELDS: Array<{ key: "growth_score" | "wlb_score" | "team_score" | "brand_score"; label: string }> = [
  { key: "growth_score", label: "成长空间" }, { key: "wlb_score", label: "WLB 节奏" }, { key: "team_score", label: "团队氛围" }, { key: "brand_score", label: "平台背书" },
];
const emptyForm = (): FormState => ({ company: "", role: "", city: "上海", base_monthly_k: 30, months: 15, sign_on_k: 0, equity_annual_k: 0, growth_score: 75, wlb_score: 70, team_score: 75, brand_score: 75, notes: "" });
const inputClass = "w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-teal-600 focus:ring-2 focus:ring-teal-600/15";
const k = (amount: number) => `${Number(amount || 0).toLocaleString("zh-CN", { maximumFractionDigits: 1 })}k`;

export default function OffersPage() {
  const [offers, setOffers] = useState<OfferItem[]>([]);
  const [weights, setWeights] = useState<OfferWeights>(DEFAULT_WEIGHTS);
  const [form, setForm] = useState<FormState>(emptyForm());
  const [priority, setPriority] = useState("");
  const [aiResult, setAiResult] = useState("");
  const [loading, setLoading] = useState(true);
  const [weightsReady, setWeightsReady] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const totalWeight = Object.values(weights).reduce((sum, value) => sum + Number(value), 0);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const payload = await apiRequest<{ items: OfferItem[]; weights?: OfferWeights } | OfferItem[]>("/offers");
      if (Array.isArray(payload)) setOffers(payload);
      else { setOffers(payload.items ?? []); if (payload.weights) setWeights(payload.weights); }
      setWeightsReady(true);
      setError("");
    } catch (err) { setError(err instanceof Error ? err.message : "Offer 数据暂时无法加载"); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  useEffect(() => {
    if (!weightsReady) return;
    const timer = window.setTimeout(async () => {
      try {
        const response = await apiRequest<{ items?: OfferItem[]; weights?: OfferWeights }>("/offers/weights", { method: "PUT", body: JSON.stringify(weights) });
        if (response.items) setOffers(response.items);
      }
      catch (err) { setError(err instanceof Error ? err.message : "权重保存失败"); }
    }, 500);
    return () => window.clearTimeout(timer);
  }, [weights, weightsReady]);

  const ranked = useMemo(() => [...offers].sort((a, b) => b.weighted_score - a.weighted_score), [offers]);

  async function addOffer(payload: FormState) {
    setSaving(true); setError(""); setNotice("");
    try {
      const created = await apiRequest<OfferItem>("/offers", { method: "POST", body: JSON.stringify(payload) });
      if (created?.id) setOffers((current) => [...current, created]); else await load();
      setForm(emptyForm()); setNotice("Offer 已加入对比矩阵");
    } catch (err) { setError(err instanceof Error ? err.message : "添加 Offer 失败"); }
    finally { setSaving(false); }
  }

  async function seedExamples() {
    setSaving(true); setError("");
    const samples: FormState[] = [
      { ...emptyForm(), company: "云杉科技", role: "后端研发工程师", city: "上海", base_monthly_k: 34, months: 16, sign_on_k: 40, equity_annual_k: 70, growth_score: 88, wlb_score: 67, team_score: 82, brand_score: 86, notes: "核心交易平台，成长快；团队节奏偏快，需确认旺季安排。" },
      { ...emptyForm(), company: "澄海智能", role: "平台工程师", city: "杭州", base_monthly_k: 30, months: 15, sign_on_k: 20, equity_annual_k: 110, growth_score: 82, wlb_score: 84, team_score: 88, brand_score: 79, notes: "平台方向匹配，协作氛围好；股权部分建议确认归属周期。" },
    ];
    try {
      for (const sample of samples) await apiRequest("/offers", { method: "POST", body: JSON.stringify(sample) });
      await load(); setNotice("两份示例 Offer 已载入，可按你的偏好调整评分。");
    } catch (err) { setError(err instanceof Error ? err.message : "载入示例失败"); }
    finally { setSaving(false); }
  }

  async function compare() {
    setSaving(true); setError("");
    try {
      const result = await apiRequest<unknown>("/offers/compare-ai", { method: "POST", body: JSON.stringify({ weights, priority_note: priority }) });
      const record = result && typeof result === "object" ? result as Record<string, unknown> : {};
      const structured = [record.recommended_company ? `## 建议优先沟通\n${record.recommended_company}` : "", record.summary ? `## 综合判断\n${record.summary}` : "", Array.isArray(record.tradeoffs) ? `## 需要权衡\n${record.tradeoffs.map((item) => `- ${String(item)}`).join("\n")}` : "", Array.isArray(record.negotiation_tips) ? `## 谈薪准备\n${record.negotiation_tips.map((item) => `- ${String(item)}`).join("\n")}` : ""].filter(Boolean).join("\n\n");
      setAiResult(String(record.markdown ?? record.content ?? record.advice ?? record.result ?? (structured || JSON.stringify(result, null, 2))));
    } catch (err) { setError(err instanceof Error ? err.message : "AI 权衡分析失败"); }
    finally { setSaving(false); }
  }

  async function remove(offer: OfferItem) {
    try { await apiRequest(`/offers/${offer.id}`, { method: "DELETE" }); setOffers((current) => current.filter((item) => item.id !== offer.id)); }
    catch (err) { setError(err instanceof Error ? err.message : "移除 Offer 失败"); }
  }

  const setWeight = (key: keyof OfferWeights, value: number) => setWeights((current) => ({ ...current, [key]: value }));
  const setField = <K extends keyof FormState>(key: K, value: FormState[K]) => setForm((current) => ({ ...current, [key]: value }));

  return <main className="mx-auto max-w-[1480px] space-y-5 px-4 py-6 sm:px-6 lg:px-8">
    <header className="flex flex-wrap items-end justify-between gap-4"><div><p className="text-sm font-medium text-teal-700">做出适合自己的选择</p><h1 className="mt-1 text-3xl font-semibold tracking-tight text-slate-950">Offer 对比</h1><p className="mt-2 text-sm text-slate-500">把薪酬、成长和工作体验放在一张桌面上。</p></div><div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2"><BarChart3 className="text-teal-800" size={17}/><span className="text-xs text-slate-500">已收集</span><span className="text-sm font-semibold tabular-nums text-slate-900">{offers.length} 份</span></div></header>
    {error && <StatusAlert>{error}</StatusAlert>}{notice && <StatusAlert tone="success">{notice}</StatusAlert>}
    <div className="grid grid-cols-1 items-start gap-5 xl:grid-cols-[minmax(0,1.45fr)_380px]">
      <section className="min-w-0 space-y-4">
        <div className="rounded-2xl border border-slate-200 bg-white p-5 sm:p-6">
          <div className="flex flex-wrap items-start justify-between gap-4"><div><p className="text-xs font-medium text-teal-700">综合比较</p><h2 className="mt-1 text-xl font-semibold text-slate-950">候选 Offer 对比矩阵</h2></div><div className="flex flex-wrap items-center gap-2"><span className={`rounded-full px-3 py-1.5 text-xs font-semibold ${totalWeight === 100 ? "bg-teal-50 text-teal-800" : "bg-amber-50 text-amber-800"}`}>权重合计 {totalWeight}</span><Button disabled={saving} onClick={() => void seedExamples()} size="sm" variant="secondary">载入示例</Button><Button disabled={saving || offers.length < 2} onClick={() => void compare()} size="sm" variant="brand"><Sparkles size={14}/>AI 权衡与谈薪建议</Button></div></div>
          <div className="mt-5 grid gap-3 sm:grid-cols-5">{WEIGHT_FIELDS.map((field) => <label className="rounded-xl bg-slate-50 px-3 py-3" key={field.key}><span className="flex items-center justify-between text-xs text-slate-600"><span>{field.label}</span><b className="tabular-nums text-slate-900">{weights[field.key]}%</b></span><input aria-label={`${field.label}权重`} className={`mt-3 h-1.5 w-full cursor-pointer appearance-none rounded-full bg-slate-200 ${field.color}`} max={100} min={0} onChange={(e) => setWeight(field.key, Number(e.target.value))} type="range" value={weights[field.key]}/></label>)}</div>
          {aiResult && <div className="mt-4 rounded-xl border border-teal-100 bg-teal-50/50 p-4"><div className="mb-2 flex items-center gap-2 text-sm font-semibold text-teal-950"><Sparkles size={15}/>AI 权衡建议</div><MarkdownContent className="text-sm text-slate-700" content={aiResult}/></div>}
        </div>
        {loading ? <Spinner label="正在读取 Offer"/> : ranked.length === 0 ? <EmptyState icon={<BarChart3 size={20}/>} title="矩阵还没有 Offer" description="在右侧录入一份，或载入示例体验比较方式。"/> : <div className="grid gap-4 lg:grid-cols-2">{ranked.map((offer, index) => <OfferCard key={offer.id} offer={offer} rank={index + 1} onRemove={() => void remove(offer)}/>)}</div>}
      </section>

      <aside className="rounded-2xl border border-slate-200 bg-white p-5 sm:p-6 xl:sticky xl:top-5"><div><p className="text-xs font-medium text-teal-700">新增候选</p><h2 className="mt-1 text-xl font-semibold text-slate-950">录入新 Offer</h2></div><form className="mt-5 space-y-4" onSubmit={(event) => { event.preventDefault(); void addOffer(form); }}>
        <div className="grid grid-cols-2 gap-3"><Field label="公司" value={form.company} onChange={(value) => setField("company", value)} placeholder="公司名称"/><Field label="岗位" value={form.role} onChange={(value) => setField("role", value)} placeholder="岗位名称"/><Field label="城市" value={form.city} onChange={(value) => setField("city", value)} placeholder="城市"/><Field label="月薪（k）" value={form.base_monthly_k} onChange={(value) => setField("base_monthly_k", Number(value))} type="number"/><Field label="薪资月数" value={form.months} onChange={(value) => setField("months", Number(value))} type="number"/><Field label="签字费（k）" value={form.sign_on_k} onChange={(value) => setField("sign_on_k", Number(value))} type="number"/><div className="col-span-2"><Field label="年度股权（k）" value={form.equity_annual_k} onChange={(value) => setField("equity_annual_k", Number(value))} type="number"/></div></div>
        <div className="space-y-3 border-t border-slate-100 pt-4">{SCORE_FIELDS.map((field) => <label className="block" key={field.key}><span className="mb-1.5 flex justify-between text-xs text-slate-600"><span>{field.label}</span><span className="font-medium tabular-nums text-slate-800">{form[field.key]}</span></span><input aria-label={field.label} className="h-1.5 w-full cursor-pointer appearance-none rounded-full bg-slate-200 accent-teal-700" max={100} min={0} onChange={(e) => setField(field.key, Number(e.target.value))} type="range" value={form[field.key]}/></label>)}</div>
        <label className="block text-xs font-medium text-slate-600">补充说明<textarea className={`${inputClass} mt-1.5 min-h-20 resize-y`} onChange={(e) => setField("notes", e.target.value)} placeholder="团队节奏、发展方向、谈薪空间…" value={form.notes}/></label>
        <Button className="w-full" disabled={saving || !form.company.trim() || !form.role.trim()} type="submit" variant="brand">+ 加入对比矩阵</Button>
      </form></aside>
    </div>
  </main>;
}

function Field({ label, value, onChange, placeholder, type = "text" }: { label: string; value: string | number; onChange: (value: string) => void; placeholder?: string; type?: string }) {
  return <label className="block text-xs font-medium text-slate-600">{label}<input className={`${inputClass} mt-1.5`} min={type === "number" ? 0 : undefined} onChange={(event) => onChange(event.target.value)} placeholder={placeholder} step={type === "number" ? "0.5" : undefined} type={type} value={value}/></label>;
}

function OfferCard({ offer, rank, onRemove }: { offer: OfferItem; rank: number; onRemove: () => void }) {
  const bars = [{ label: "成长空间", value: offer.growth_score, color: "bg-emerald-500" }, { label: "WLB 节奏", value: offer.wlb_score, color: "bg-sky-500" }, { label: "团队氛围", value: offer.team_score, color: "bg-indigo-500" }, { label: "平台背书", value: offer.brand_score, color: "bg-amber-500" }];
  return <article className="rounded-2xl border border-slate-200 bg-white p-5"><div className="flex items-start justify-between gap-3"><div className="flex min-w-0 items-start gap-3"><CircleBadge value={`#${rank}`} tone={rank === 1 ? "gold" : "slate"} size="md"/><div className="min-w-0"><h3 className="truncate text-lg font-semibold text-slate-950">{offer.company}</h3><p className="mt-0.5 truncate text-xs text-slate-500">{offer.city} · {offer.role}</p></div></div><button aria-label={`移除 ${offer.company}`} className="rounded-lg p-2 text-slate-400 hover:bg-rose-50 hover:text-rose-600" onClick={onRemove} type="button"><Trash2 size={15}/></button></div>
    <div className="mt-4 flex items-end justify-between rounded-xl bg-[#0f3d3e] px-4 py-3 text-white"><div><p className="text-[11px] text-teal-50/70">加权得分</p><p className="mt-0.5 text-xs text-teal-50/80">按当前权重计算</p></div><p className="text-3xl font-semibold tabular-nums">{Math.round(offer.weighted_score)}<span className="ml-1 text-sm font-normal text-teal-100/70">/100</span></p></div>
    <div className="mt-3 grid grid-cols-3 divide-x divide-slate-100 rounded-xl border border-slate-100 py-2.5 text-center"><Comp label="首年总包" value={k(offer.first_year_total_k)}/><Comp label="年度现金" value={k(offer.annual_cash_k)}/><Comp label="Base × 月数" value={`${k(offer.base_monthly_k)} × ${offer.months}`}/></div>
    <div className="mt-4 space-y-2.5">{bars.map((bar) => <div key={bar.label}><div className="mb-1 flex justify-between text-[11px] text-slate-500"><span>{bar.label}</span><span className="tabular-nums">{bar.value}</span></div><div className="h-1.5 overflow-hidden rounded-full bg-slate-100"><div className={`h-full rounded-full ${bar.color}`} style={{ width: `${Math.max(0, Math.min(100, bar.value))}%`}}/></div></div>)}</div>
    {offer.notes && <p className="mt-4 border-t border-slate-100 pt-3 text-xs leading-5 text-slate-600">{offer.notes}</p>}
  </article>;
}
function Comp({ label, value }: { label: string; value: string }) { return <div className="min-w-0 px-1"><p className="truncate text-[10px] text-slate-400">{label}</p><p className="mt-1 truncate text-xs font-semibold tabular-nums text-slate-800">{value}</p></div>; }
