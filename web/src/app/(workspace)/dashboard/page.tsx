"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { ArrowRight, BookOpen, CalendarDays, CheckCircle2, CircleAlert, FileText, Gauge, Layers3, Sparkles } from "lucide-react";
import { apiRequest } from "@/lib/api";
import { formatShortDate } from "@/lib/format";
import type { DashboardOverview, KnowledgeGraph } from "@/lib/types";
import KnowledgeCompass from "@/components/dashboard/KnowledgeCompass";
import { Button, EmptyState, Spinner, StatusAlert } from "@/components/ui/Primitives";

const QUICK_LINKS = [
  { key: "schedule", icon: CalendarDays, fallback: "面试日程", href: "/schedule" },
  { key: "interviews", icon: Gauge, fallback: "模拟面试", href: "/interviews" },
  { key: "resumes", icon: FileText, fallback: "我的简历", href: "/resumes" },
  { key: "board", icon: Layers3, fallback: "投递看板", href: "/board" },
  { key: "library", icon: BookOpen, fallback: "资料库", href: "/library" },
];

export default function DashboardPage() {
  const [overview, setOverview] = useState<DashboardOverview | null>(null);
  const [graph, setGraph] = useState<KnowledgeGraph | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    let active = true;
    Promise.all([apiRequest<DashboardOverview>("/dashboard/overview"), apiRequest<KnowledgeGraph>("/dashboard/graph")])
      .then(([overviewData, graphData]) => { if (active) { setOverview(overviewData); setGraph(graphData); } })
      .catch((err: unknown) => { if (active) setError(err instanceof Error ? err.message : "工作台暂时无法载入"); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);
  const score = useMemo(() => {
    if (overview?.latest_score != null && overview.latest_score > 0) return overview.latest_score <= 1 ? overview.latest_score * 100 : overview.latest_score;
    const scores = (overview?.timeline ?? []).map((item) => item.title.match(/(\d+(?:\.\d+)?)\s*分/)?.[1]).filter(Boolean).map(Number).filter((value) => value > 0);
    return scores[0] ?? null;
  }, [overview]);
  if (loading) return <div className="flex min-h-[55vh] items-center justify-center"><Spinner label="正在整理你的工作台" /></div>;
  if (error || !overview || !graph) return <div className="mx-auto max-w-2xl pt-12">{error ? <StatusAlert>{error}</StatusAlert> : <EmptyState title="工作台暂时不可用" description="请稍后再试。" />}</div>;
  const mastered = graph.summary.mastered + (graph.nodes.filter((node) => node.data.status === "proficient").length ?? 0);
  const reinforce = graph.summary.at_risk + graph.summary.gap;
  const heroLink = overview.headline.primary_cta.href || "/interviews";
  return <div className="mx-auto max-w-[1440px] space-y-5 pb-8">
    <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_320px]">
      <main className="min-w-0 space-y-5">
        <section className="relative overflow-hidden rounded-3xl bg-[#0F3D3E] p-6 text-white shadow-sm sm:p-8"><div className="absolute -right-10 -top-20 h-64 w-64 rounded-full border border-white/10" /><div className="absolute -right-1 top-4 h-40 w-40 rounded-full border border-white/10" /><div className="relative max-w-3xl"><div className="mb-4 inline-flex items-center gap-2 rounded-full border border-white/20 bg-white/10 px-3 py-1.5 text-xs text-emerald-50"><Sparkles size={13} />今天的成长路线</div><h1 className="max-w-2xl text-2xl font-semibold leading-tight tracking-tight sm:text-[32px]">{overview.headline.title}</h1><p className="mt-3 max-w-xl text-sm leading-6 text-white/70">{overview.headline.subtitle}</p><div className="mt-6 flex flex-wrap items-center gap-3"><Link href={heroLink}><Button variant="secondary" className="border-white bg-white text-[#0F3D3E] hover:bg-emerald-50">{overview.headline.primary_cta.label}<ArrowRight size={15} /></Button></Link><Link href={overview.headline.secondary_cta.href || "/interviews"} className="inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm text-white/80 hover:bg-white/10 hover:text-white">{overview.headline.secondary_cta.label}<ArrowRight size={14} /></Link></div></div></section>
        <section className="grid gap-3 sm:grid-cols-3">{[{ label: "已熟练", value: mastered, suffix: "项", icon: CheckCircle2, tone: "text-emerald-700 bg-emerald-50" }, { label: "待补强", value: reinforce, suffix: "项", icon: CircleAlert, tone: "text-amber-700 bg-amber-50" }, { label: "最近得分", value: score == null ? "—" : Math.round(score), suffix: score == null ? "" : "分", icon: Gauge, tone: "text-teal-800 bg-teal-50" }].map((stat) => <div key={stat.label} className="flex items-center gap-3 rounded-2xl border border-slate-200 bg-white px-4 py-4 shadow-sm shadow-slate-900/[.02]"><span className={`flex h-10 w-10 items-center justify-center rounded-xl ${stat.tone}`}><stat.icon size={18} /></span><div><p className="text-xs text-slate-500">{stat.label}</p><p className="mt-0.5 text-xl font-semibold tabular-nums text-slate-900">{stat.value}<span className="ml-1 text-xs font-normal text-slate-400">{stat.suffix}</span></p></div></div>)}</section>
        <KnowledgeCompass graph={graph} />
      </main>
      <aside className="space-y-5">
        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm shadow-slate-900/[.02]"><div className="flex items-center justify-between"><h2 className="text-base font-semibold text-slate-900">最近进展</h2><span className="text-xs text-slate-400">持续积累中</span></div>{overview.timeline.length ? <div className="mt-4 space-y-4">{overview.timeline.slice(0, 6).map((item, index) => <Link href={item.href || "#"} key={item.id} className="group relative flex gap-3"><span className="relative mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-teal-50 text-teal-700"><span className="h-2 w-2 rounded-full bg-teal-600" />{index < overview.timeline.length - 1 && <span className="absolute left-1/2 top-7 h-9 w-px -translate-x-1/2 bg-slate-200" />}</span><span className="min-w-0 flex-1"><span className="flex items-center justify-between gap-2"><span className="truncate text-sm font-medium text-slate-800 group-hover:text-teal-800">{item.title}</span><span className="shrink-0 text-[10px] text-slate-400">{formatShortDate(item.occurred_at)}</span></span><span className="mt-1 block text-xs leading-5 text-slate-500">{item.detail}</span></span></Link>)}</div> : <p className="mt-4 text-sm text-slate-500">完成一次练习后，进展会出现在这里。</p>}<Link href="/settings?tab=issues" className="mt-4 flex items-center justify-between rounded-xl bg-[#f4f8f6] px-3.5 py-3 text-sm text-[#0F3D3E] hover:bg-teal-50"><span>仍有 {overview.open_issues_count} 条待处理提示</span><ArrowRight size={15} /></Link></section>
        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm shadow-slate-900/[.02]"><h2 className="text-base font-semibold text-slate-900">快捷入口</h2><div className="mt-3 space-y-2">{QUICK_LINKS.map(({ key, icon: Icon, fallback }) => { const card = overview.quick_cards[key]; return <Link href={card?.href ?? "/"} key={key} className="flex items-center gap-3 rounded-xl px-2.5 py-2.5 transition hover:bg-slate-50"><span className="flex h-9 w-9 items-center justify-center rounded-xl bg-slate-100 text-slate-600"><Icon size={16} /></span><span className="min-w-0 flex-1"><span className="block text-sm font-medium text-slate-800">{card?.label ?? fallback}</span><span className="mt-0.5 block truncate text-xs text-slate-500">{card?.summary ?? "继续推进你的求职计划"}</span></span><ArrowRight size={14} className="text-slate-400" /></Link>; })}</div></section>
        {overview.urgent_interview && <Link href={overview.urgent_interview.sprint_href} className="block rounded-2xl border border-amber-200 bg-amber-50 p-5"><div className="flex items-center gap-2 text-xs font-medium text-amber-800"><CalendarDays size={14} />即将开始的面试</div><p className="mt-2 text-base font-semibold text-slate-900">{overview.urgent_interview.company ?? "目标公司"}</p><p className="mt-1 text-sm text-slate-700">{overview.urgent_interview.title}</p><p className="mt-3 text-xs text-amber-800">还有 {overview.urgent_interview.hours_left} 小时 <ArrowRight className="ml-1 inline" size={13} /></p></Link>}
      </aside>
    </div>
  </div>;
}
