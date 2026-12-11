"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowLeft, ArrowRight, Bookmark, Search } from "lucide-react";
import { apiRequest } from "@/lib/api";
import type { QuestionBankItem, QuestionBankListResponse } from "@/lib/types";
import { topicLabel } from "@/lib/format";

const roles = [
  ["", "全部"], ["backend", "后端"], ["algorithm", "AI与算法"], ["frontend", "前端"],
  ["data", "数据"], ["behavioral", "行为面"], ["pm", "产品"], ["design", "设计"], ["ops", "运营"],
];
const levels = [["", "全部"], ["1", "L1 基础"], ["2", "L2 进阶"], ["3", "L3 架构"]];
const pill = (active: boolean) => `rounded-full px-3 py-1.5 text-xs font-medium transition ${active ? "bg-[#0f3d3e] text-white" : "bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-teal-50 hover:text-teal-800"}`;

export default function QuestionBankPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [query, setQuery] = useState("");
  const [submittedQuery, setSubmittedQuery] = useState("");
  const [role, setRole] = useState("");
  const [level, setLevel] = useState("");
  const [page, setPage] = useState(1);
  const [result, setResult] = useState<QuestionBankListResponse>({ items: [], total: 0, page: 1, page_size: 12 });
  const [selected, setSelected] = useState<QuestionBankItem | null>(null);
  const [outlineOpen, setOutlineOpen] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const focus = searchParams.get("focus");

  const load = useCallback(async () => {
    setLoading(true); setError("");
    const params = new URLSearchParams({ page: String(page), page_size: "12" });
    if (submittedQuery.trim()) params.set("q", submittedQuery.trim());
    if (role) params.set("role_category", role);
    if (level) params.set("difficulty_level", level);
    try {
      const data = await apiRequest<QuestionBankListResponse>(`/interviews/question-bank?${params}`);
      setResult(data);
      setSelected((current) => data.items.find((item) => item.id === current?.id) ?? data.items[0] ?? null);
    } catch (e) { setError(e instanceof Error ? e.message : "题库暂时无法加载"); }
    finally { setLoading(false); }
  }, [page, submittedQuery, role, level]);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => { if (focus && result.items.length) setSelected(result.items.find((item) => item.topic_key === focus) ?? result.items[0]); }, [focus, result.items]);
  const pageCount = Math.max(1, Math.ceil(result.total / result.page_size));
  const selectedRole = useMemo(() => roles.find(([value]) => value === selected?.role_category)?.[1] ?? selected?.role_category, [selected]);

  return <main className="flex h-[calc(100vh-96px)] min-h-0 flex-col gap-3 text-slate-800">
    <section className="shrink-0 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3"><div><h1 className="text-xl font-semibold tracking-tight text-[#0f3d3e]">精修题库</h1><p className="mt-0.5 text-xs text-slate-500">按主题练习，把每一次回答都变成可复用的经验</p></div><span className="rounded-full bg-teal-50 px-3 py-1 text-xs font-semibold text-teal-800">共 {result.total} 题</span></div>
        <form className="flex w-full max-w-md gap-2" onSubmit={(event) => { event.preventDefault(); setPage(1); setSubmittedQuery(query); }}>
          <label className="flex min-w-0 flex-1 items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3"><Search size={16} className="text-slate-400"/><input aria-label="搜索题目" className="h-9 min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-slate-400" placeholder="搜索题目、主题或关键词" value={query} onChange={(e) => setQuery(e.target.value)}/></label>
          <button className="rounded-xl bg-[#0f3d3e] px-4 text-sm font-medium text-white hover:bg-[#164f4f]" type="submit">搜索</button>
        </form>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2"><span className="w-10 text-xs text-slate-400">方向</span>{roles.map(([value, label]) => <button key={value} className={pill(role === value)} onClick={() => { setRole(value); setPage(1); }}>{label}</button>)}</div>
      <div className="mt-2 flex flex-wrap items-center gap-2"><span className="w-10 text-xs text-slate-400">难度</span>{levels.map(([value, label]) => <button key={value} className={pill(level === value)} onClick={() => { setLevel(value); setPage(1); }}>{label}</button>)}</div>
    </section>

    <section className="grid min-h-0 flex-1 grid-cols-1 gap-4 lg:grid-cols-[380px_minmax(0,1fr)]">
      <div className="flex min-h-0 flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3"><span className="text-sm font-semibold">题目列表</span><span className="text-xs text-slate-400">{result.total} 道精选题</span></div>
        <div className="min-h-0 flex-1 space-y-2 overflow-y-auto p-3">
          {loading && <div className="rounded-xl bg-slate-50 p-5 text-center text-sm text-slate-400">正在整理题目…</div>}
          {!loading && error && <div className="rounded-xl bg-rose-50 p-4 text-sm text-rose-700">{error}</div>}
          {!loading && !error && !result.items.length && <div className="rounded-xl bg-slate-50 p-6 text-center text-sm text-slate-500">没有找到匹配题目，试试调整筛选条件。</div>}
          {!loading && result.items.map((item) => <button key={item.id} onClick={() => { setSelected(item); setOutlineOpen(false); }} className={`w-full rounded-xl border p-3 text-left transition ${selected?.id === item.id ? "border-teal-300 bg-teal-50/70 shadow-sm" : "border-slate-100 hover:border-slate-200 hover:bg-slate-50"}`}>
            <div className="mb-2 flex items-center justify-between gap-2"><span className="truncate text-[11px] font-medium text-teal-800">{item.domain_group} · {topicLabel(item.topic_key, item.topic_label)}</span><span className="shrink-0 rounded-full bg-white px-2 py-0.5 text-[10px] text-slate-500 ring-1 ring-slate-200">L{item.difficulty_level}</span></div>
            <p className="line-clamp-2 text-sm font-medium leading-6 text-slate-800">{item.question_text}</p><div className="mt-2 flex items-center justify-between text-[11px] text-slate-400"><span>{item.company_tags?.slice(0, 2).join(" · ") || "通用面试题"}</span><span>{item.rubric?.length ?? 0} 项评分点</span></div>
          </button>)}
        </div>
        <div className="flex shrink-0 items-center justify-between border-t border-slate-100 px-3 py-2.5 text-xs text-slate-500"><button aria-label="上一页" disabled={page <= 1} onClick={() => setPage((n) => Math.max(1, n - 1))} className="inline-flex items-center gap-1 rounded-lg px-2 py-1 hover:bg-slate-100 disabled:opacity-40"><ArrowLeft size={14}/>上一页</button><span>第 {page}/{pageCount} 页</span><button aria-label="下一页" disabled={page >= pageCount} onClick={() => setPage((n) => Math.min(pageCount, n + 1))} className="inline-flex items-center gap-1 rounded-lg px-2 py-1 hover:bg-slate-100 disabled:opacity-40">下一页<ArrowRight size={14}/></button></div>
      </div>

      <article className="flex min-h-0 flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        {!selected ? <div className="grid flex-1 place-items-center text-sm text-slate-400">选择一道题，查看考察重点与评分框架</div> : <>
          <div className="min-h-0 flex-1 overflow-y-auto p-5 lg:p-7">
            <div className="flex flex-wrap gap-2"><span className="rounded-full bg-teal-50 px-3 py-1 text-xs font-medium text-teal-800">{selected.domain_group}</span><span className="rounded-full bg-slate-100 px-3 py-1 text-xs text-slate-600">{topicLabel(selected.topic_key, selected.topic_label)}</span><span className="rounded-full bg-amber-50 px-3 py-1 text-xs font-medium text-amber-800">难度 L{selected.difficulty_level}</span><span className="rounded-full bg-slate-100 px-3 py-1 text-xs text-slate-600">{selectedRole}</span>{selected.company_tags?.map((company) => <span key={company} className="rounded-full border border-slate-200 px-3 py-1 text-xs text-slate-500">{company}</span>)}</div>
            <p className="mt-5 text-lg font-semibold leading-relaxed text-slate-900">{selected.question_text}</p>
            <div className="mt-6"><h2 className="text-sm font-semibold text-slate-800">评分要点</h2><div className="mt-3 grid gap-2 sm:grid-cols-2">{selected.rubric?.map((item, index) => <div key={`${item.point}-${index}`} className="rounded-xl border border-slate-100 bg-slate-50 p-3"><div className="flex items-start justify-between gap-3"><span className="text-sm font-medium text-slate-800">{item.point}</span><span className="shrink-0 rounded-full bg-teal-100 px-2 py-0.5 text-xs font-semibold text-teal-800">{item.weight}%</span></div><p className="mt-1.5 text-xs leading-5 text-slate-500">{item.detail}</p></div>)}</div></div>
            {!!selected.followups?.length && <div className="mt-6"><h2 className="text-sm font-semibold">递进追问</h2><ol className="mt-2 space-y-2">{selected.followups.map((question, index) => <li key={question} className="flex gap-3 rounded-xl border border-slate-100 px-3 py-2.5"><span className="text-xs font-semibold text-teal-700">{index + 1}</span><span className="text-sm leading-6 text-slate-700">{question}</span></li>)}</ol></div>}
            {!!selected.common_pitfalls?.length && <div className="mt-6"><h2 className="text-sm font-semibold">常见失分点</h2><ul className="mt-2 space-y-2">{selected.common_pitfalls.map((pitfall) => <li key={pitfall} className="rounded-xl bg-amber-50/70 px-3 py-2 text-sm leading-6 text-amber-900">{pitfall}</li>)}</ul></div>}
            <div className="mt-6 overflow-hidden rounded-xl border border-slate-200"><button aria-expanded={outlineOpen} onClick={() => setOutlineOpen((open) => !open)} className="flex w-full items-center justify-between px-4 py-3 text-sm font-medium hover:bg-slate-50"><span className="inline-flex items-center gap-2"><Bookmark size={15} className="text-teal-700"/>参考回答框架</span><span className="text-xs text-slate-400">{outlineOpen ? "收起" : "展开"}</span></button>{outlineOpen && <div className="border-t border-slate-100 px-4 py-3 text-sm leading-7 text-slate-600">{selected.reference_outline || "暂无回答框架。"}</div>}</div>
          </div>
          <div className="flex shrink-0 items-center justify-between gap-3 border-t border-slate-100 bg-white px-5 py-3"><span className="text-xs text-slate-400">围绕结构、证据与结果展开回答</span><button onClick={() => router.push(`/interviews?focus=${encodeURIComponent(selected.topic_key)}`)} className="rounded-xl bg-[#0f3d3e] px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-[#164f4f]">开始模拟面试</button></div>
        </>}
      </article>
    </section>
  </main>;
}
