"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowRight, AudioLines, BookOpenCheck, CalendarDays, Check, Clock3, LoaderCircle, MessageSquareText, Sparkles } from "lucide-react";
import AppSelect from "@/components/ui/AppSelect";
import CircleBadge from "@/components/ui/CircleBadge";
import { apiRequest } from "@/lib/api";
import { formatShortDate, INTERVIEW_TYPE_LABELS } from "@/lib/format";
import type { ApplicationBoard, InterviewOverview } from "@/lib/types";

const types = [
  { value: "tech_1", label: "技术一面" }, { value: "tech_2", label: "技术二面" },
  { value: "hr", label: "HR 面试" }, { value: "behavioral", label: "行为面" }, { value: "comprehensive", label: "综合终面" },
];
const counts = [4, 6, 8, 10];
const asList = (value: unknown): InterviewOverview | null => value && typeof value === "object" ? value as InterviewOverview : null;

export default function InterviewsPage() {
  const router = useRouter();
  const search = useSearchParams();
  const focus = search.get("focus");
  const [overview, setOverview] = useState<InterviewOverview | null>(null);
  const [board, setBoard] = useState<ApplicationBoard | null>(null);
  const [applicationId, setApplicationId] = useState("");
  const [interviewType, setInterviewType] = useState("tech_1");
  const [totalQuestions, setTotalQuestions] = useState(6);
  const [days, setDays] = useState("14");
  const [mode, setMode] = useState<"text" | "voice">("text");
  const [loading, setLoading] = useState(true);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    Promise.all([apiRequest<unknown>("/interviews"), apiRequest<ApplicationBoard>("/applications/board")])
      .then(([interviews, applications]) => { if (live) { setOverview(asList(interviews)); setBoard(applications); } })
      .catch((e) => { if (live) setError(e instanceof Error ? e.message : "练习资料加载失败"); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, []);

  const applications = useMemo(() => board?.columns.flatMap((column) => column.items) ?? [], [board]);
  const selectedDays = days.trim() === "" ? null : Math.max(0, Math.min(3650, Number(days) || 0));
  const strategy = selectedDays !== null && selectedDays <= 7
    ? { title: "冲刺收敛", body: "优先收紧高频薄弱点，把练习留给临场表达。", weight: 86, color: "bg-amber-500", caption: "集中复测 · 夯实高频" }
    : selectedDays !== null && selectedDays <= 14
      ? { title: "查漏补缺", body: "围绕薄弱主题补齐关键概念，再用追问检验掌握程度。", weight: 68, color: "bg-teal-600", caption: "补足短板 · 适度拓展" }
      : { title: "探索与巩固并行", body: "保持主题覆盖面，同时为高价值薄弱点安排复测。", weight: 48, color: "bg-[#0f3d3e]", caption: "拓展覆盖 · 稳定积累" };

  async function startSession() {
    setStarting(true); setError("");
    try {
      const res = await apiRequest<{ session?: { id?: string }; id?: string }>("/interviews/sessions", {
        method: "POST", body: JSON.stringify({ application_id: applicationId || null, interview_type: interviewType, mode, total_questions: totalQuestions, days_until_interview: selectedDays }),
      });
      const id = res.session?.id ?? res.id;
      if (!id) throw new Error("练习已创建，但没有收到场次编号");
      router.push(`/interviews/${id}`);
    } catch (e) { setError(e instanceof Error ? e.message : "暂时无法开始练习"); }
    finally { setStarting(false); }
  }

  const history = overview?.sessions ?? [];
  const current = overview?.continue_session;
  const recommended = overview?.recommended_topic;
  return <main className="space-y-5 pb-7 text-slate-800">
    <header className="flex flex-wrap items-end justify-between gap-3"><div><p className="text-sm font-medium text-teal-700">把准备变成稳定发挥</p><h1 className="mt-1 text-2xl font-semibold tracking-tight text-[#0f3d3e]">模拟面试</h1><p className="mt-1 text-sm text-slate-500">按面试节奏练习，让每个答案都有清晰结构。</p></div>{focus && <span className="rounded-full bg-teal-50 px-3 py-1.5 text-xs font-medium text-teal-800">本次重点：{focus}</span>}</header>
    {error && <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{error}</div>}
    <section className="grid gap-4 xl:grid-cols-[minmax(0,1.45fr)_minmax(320px,.8fr)]">
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm lg:p-6">
        <div className="flex items-center gap-3"><CircleBadge value={1} tone="teal" size="md"/><div><h2 className="font-semibold text-slate-900">配置练习</h2><p className="text-xs text-slate-500">让题目贴近你的投递与面试阶段</p></div></div>
        <div className="mt-5 grid gap-4 sm:grid-cols-2">
          <label className="space-y-1.5 text-xs font-medium text-slate-600"><span className="inline-flex items-center gap-1.5"><CalendarDays size={14}/>关联投递</span><AppSelect value={applicationId} onChange={setApplicationId} ariaLabel="关联投递" placeholder="不关联投递" options={[{ value: "", label: "不关联投递" }, ...applications.map((app) => ({ value: app.id, label: `${app.company} · ${app.title}` }))]}/></label>
          <label className="space-y-1.5 text-xs font-medium text-slate-600"><span className="inline-flex items-center gap-1.5"><BookOpenCheck size={14}/>面试类型</span><AppSelect value={interviewType} onChange={setInterviewType} ariaLabel="面试类型" options={types}/></label>
          <div><span className="text-xs font-medium text-slate-600">练习题数</span><div className="mt-1.5 flex gap-2">{counts.map((count) => <button key={count} onClick={() => setTotalQuestions(count)} className={`flex-1 rounded-lg py-2 text-sm font-medium transition ${totalQuestions === count ? "bg-teal-700 text-white" : "bg-slate-50 text-slate-600 ring-1 ring-slate-200 hover:bg-teal-50"}`}>{count} 道</button>)}</div></div>
          <label className="space-y-1.5 text-xs font-medium text-slate-600"><span className="inline-flex items-center gap-1.5"><Clock3 size={14}/>距离面试天数</span><input aria-label="距离面试天数" className="h-10 w-full rounded-lg border border-slate-200 px-3 text-sm font-medium text-slate-800 outline-none focus:border-teal-600 focus:ring-2 focus:ring-teal-100" type="number" min={0} max={3650} value={days} onChange={(e) => setDays(e.target.value)} placeholder="暂未确定"/></label>
        </div>
        <div className="mt-5"><span className="text-xs font-medium text-slate-600">回答方式</span><div className="mt-2 grid gap-3 sm:grid-cols-2">
          {(["text", "voice"] as const).map((value) => <button key={value} onClick={() => setMode(value)} className={`flex items-start gap-3 rounded-xl border p-3.5 text-left transition ${mode === value ? "border-teal-400 bg-teal-50/70 ring-1 ring-teal-200" : "border-slate-200 hover:border-slate-300"}`}><span className={`grid h-9 w-9 place-items-center rounded-lg ${mode === value ? "bg-teal-700 text-white" : "bg-slate-100 text-slate-600"}`}>{value === "text" ? <MessageSquareText size={18}/> : <AudioLines size={18}/>}</span><span><span className="block text-sm font-semibold text-slate-800">{value === "text" ? "文字回答" : "语音模拟"}</span><span className="mt-0.5 block text-xs leading-5 text-slate-500">{value === "text" ? "沉淀思路，逐题打磨表达" : "进入沉浸语音练习间"}</span></span>{mode === value && <Check className="ml-auto text-teal-700" size={16}/>}</button>)}
        </div></div>
        <button disabled={starting} onClick={() => void startSession()} className="mt-5 inline-flex h-11 w-full items-center justify-center gap-2 rounded-xl bg-[#0f3d3e] text-sm font-semibold text-white shadow-sm transition hover:bg-[#164f4f] disabled:cursor-wait disabled:opacity-70">{starting ? <LoaderCircle className="animate-spin" size={17}/> : <Sparkles size={17}/>}开始模拟面试</button>
      </div>

      <aside className="space-y-4">
        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm"><div className="flex items-center justify-between"><div><h2 className="font-semibold text-slate-900">练习策略曲线</h2><p className="mt-1 text-xs text-slate-500">{strategy.caption}</p></div><span className="rounded-full bg-teal-50 px-2.5 py-1 text-xs font-semibold text-teal-800">{strategy.weight}%</span></div><div className="mt-5 flex items-end justify-between"><span className="text-lg font-semibold text-[#0f3d3e]">{strategy.title}</span><span className="text-xs text-slate-400">{selectedDays === null ? "未设定日期" : `${selectedDays} 天后`}</span></div><div className="mt-2 h-2 overflow-hidden rounded-full bg-slate-100"><div className={`h-full rounded-full transition-all duration-300 ${strategy.color}`} style={{ width: `${strategy.weight}%` }}/></div><p className="mt-3 text-sm leading-6 text-slate-600">{strategy.body}</p><div className="mt-4 flex justify-between border-t border-slate-100 pt-3 text-[11px] text-slate-400"><span>拓展探索</span><span>重点复测</span></div></section>
        {current && <button onClick={() => router.push(`/interviews/${current.id}`)} className="flex w-full items-center gap-3 rounded-2xl border border-teal-200 bg-teal-50/60 p-4 text-left transition hover:bg-teal-50"><span className="grid h-10 w-10 place-items-center rounded-xl bg-white text-teal-700"><MessageSquareText size={18}/></span><span className="min-w-0 flex-1"><span className="block text-sm font-semibold text-slate-900">继续进行中的面试</span><span className="mt-1 block text-xs text-slate-500">接着完成上次未结束的练习</span></span><ArrowRight size={16} className="text-teal-700"/></button>}
        {recommended && <div className="rounded-2xl border border-amber-200 bg-amber-50/70 p-4"><div className="flex items-start gap-3"><span className="grid h-9 w-9 place-items-center rounded-xl bg-white text-amber-700"><Sparkles size={17}/></span><div className="min-w-0 flex-1"><p className="text-sm font-semibold text-amber-950">建议优先复测</p><p className="mt-1 text-sm text-amber-900">{recommended.label || recommended.topic_key}</p><button onClick={() => router.push(`/question-bank?focus=${encodeURIComponent(recommended.topic_key)}`)} className="mt-2 text-xs font-semibold text-amber-800 underline decoration-amber-400 underline-offset-4">查看相关题目</button></div></div></div>}
        {!loading && overview && <div className="grid grid-cols-2 gap-3">{[["已评估主题", overview.memory_summary.assessed_topics], ["待巩固主题", overview.memory_summary.at_risk_topics + overview.memory_summary.gap_topics]].map(([label, value]) => <div key={label} className="rounded-xl border border-slate-200 bg-white p-3"><p className="text-xs text-slate-500">{label}</p><p className="mt-1 text-xl font-semibold text-[#0f3d3e]">{value}</p></div>)}</div>}
      </aside>
    </section>
    <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm"><div className="flex items-center justify-between border-b border-slate-100 px-5 py-4"><div><h2 className="font-semibold text-slate-900">最近面试记录</h2><p className="mt-0.5 text-xs text-slate-500">查看练习进度与复盘结果</p></div><span className="text-xs text-slate-400">{history.length} 场</span></div>{history.length ? <div className="divide-y divide-slate-100">{history.slice(0, 5).map((session) => { const completed = session.status === "completed"; return <button key={session.id} onClick={() => router.push(`/interviews/${session.id}${completed ? "/report" : ""}`)} className="flex w-full items-center gap-3 px-5 py-3.5 text-left transition hover:bg-slate-50"><span className="grid h-9 w-9 place-items-center rounded-full bg-slate-100 text-slate-500"><MessageSquareText size={16}/></span><span className="min-w-0 flex-1"><span className="block text-sm font-medium text-slate-800">{INTERVIEW_TYPE_LABELS[session.interview_type] ?? "模拟面试"}</span><span className="mt-1 block text-xs text-slate-400">{formatShortDate(session.created_at)}</span></span>{completed && session.total_score != null ? <span className="text-sm font-semibold text-teal-800">{session.total_score} 分</span> : <span className="rounded-full bg-amber-100 px-2.5 py-1 text-xs font-medium text-amber-800">进行中</span>}<ArrowRight size={15} className="text-slate-300"/></button>; })}</div> : <div className="px-5 py-8 text-center text-sm text-slate-400">{loading ? "正在读取面试记录…" : "还没有面试记录，开始第一场练习吧。"}</div>}</section>
  </main>;
}
