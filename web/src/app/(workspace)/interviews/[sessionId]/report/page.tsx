"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, Check, ChevronDown, Clock3, MessageCircleMore, Volume2 } from "lucide-react";
import ReportCharts from "@/components/interviews/ReportCharts";
import { apiRequest } from "@/lib/api";
import { formatShortDate, INTERVIEW_TYPE_LABELS, topicLabel } from "@/lib/format";
import type { InterviewReportPayload } from "@/lib/types";

function readTextList(value: unknown): string[] {
  if (Array.isArray(value)) return value.map((item) => typeof item === "string" ? item : item && typeof item === "object" ? String((item as { detail?: unknown; point?: unknown }).detail ?? (item as { point?: unknown }).point ?? "") : "").filter(Boolean);
  return typeof value === "string" && value ? [value] : [];
}

export default function InterviewReportPage() {
  const { sessionId } = useParams<{ sessionId: string }>();
  const [data, setData] = useState<InterviewReportPayload | null>(null);
  const [expanded, setExpanded] = useState<string[]>([]);
  const [onlyWeak, setOnlyWeak] = useState(false);
  const [askedTopics, setAskedTopics] = useState<string[]>([]);
  const [notes, setNotes] = useState("");
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    void apiRequest<InterviewReportPayload>(`/interviews/sessions/${sessionId}/report`)
      .then((value) => {
        setData(value);
        const checklist = value.post_checklist ?? value.report?.post_interview_checklist;
        if (checklist) {
          setAskedTopics(checklist.asked_topics ?? []);
          setNotes(checklist.notes ?? "");
          setSaved(true);
        }
      })
      .catch((e) => setError(e instanceof Error ? e.message : "无法载入复盘报告"));
  }, [sessionId]);
  if (error) return <main className="rounded-2xl border border-rose-200 bg-rose-50 p-5 text-sm text-rose-700">{error}</main>;
  if (!data) return <main className="py-20 text-center text-sm text-slate-400">正在生成复盘视图…</main>;
  const report = data.report;
  const allTurns = data.turns ?? report.turns ?? [];
  const speechStats = report.speech_stats ?? { duration_min: 0, words_per_min: 0, followup_count: 0 };
  const realInterview = data.session.session_kind === "real" || data.session.session_kind === "audio_review";
  const filteredTurns = allTurns.filter((turn) => !onlyWeak || turn.score == null || turn.score < 70);
  const checklistTopics = allTurns.map((turn) => turn.topic_label || topicLabel(turn.topic_key));
  const reliability = Math.round((data.source_reliability ?? 0) * 100);
  const verdictLabel: Record<string, string> = { strong: "表现扎实", pass: "达到预期", needs_work: "继续加强", fail: "重点补强" };
  const toggleTurn = (id: string) => setExpanded((current) => current.includes(id) ? current.filter((item) => item !== id) : [...current, id]);
  const saveChecklist = async () => {
    if (!askedTopics.length) { setError("至少勾选一个实际聊到的主题。"); return; }
    setSaving(true); setError("");
    try { await apiRequest(`/interviews/sessions/${sessionId}/post-checklist`, { method: "POST", body: JSON.stringify({ asked_topics: askedTopics, notes }) }); setSaved(true); }
    catch (e) { setError(e instanceof Error ? e.message : "保存清单失败"); }
    finally { setSaving(false); }
  };
  return <main className="space-y-5 pb-8 text-slate-800">
    <header className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm lg:p-6"><div className="flex flex-wrap items-start justify-between gap-4"><div><Link href="/interviews" className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500 hover:text-teal-800"><ArrowLeft size={14}/>返回面试练习</Link><div className="mt-4 flex flex-wrap items-center gap-2"><span className="rounded-full bg-teal-50 px-2.5 py-1 text-xs font-semibold text-teal-800">{INTERVIEW_TYPE_LABELS[data.session.interview_type] ?? "面试复盘"}</span><span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs text-slate-500">{formatShortDate(data.session.completed_at ?? data.session.created_at)}</span></div><h1 className="mt-3 text-2xl font-semibold tracking-tight text-[#0f3d3e]">本场多维复盘</h1><p className="mt-1 max-w-xl text-sm leading-6 text-slate-500">{report.verdict_label || "梳理表现亮点，找到下一次练习的着力点。"}</p></div><div className="flex items-center gap-3"><div className="rounded-2xl bg-[#0f3d3e] px-5 py-3 text-center text-white"><span className="block text-3xl font-semibold tabular-nums">{report.overall_score}<span className="ml-1 text-sm font-normal text-teal-100">分</span></span><span className="mt-1 block text-[11px] text-teal-100">综合得分</span></div><div className="space-y-2"><span className="block rounded-full bg-amber-50 px-3 py-1 text-center text-xs font-medium text-amber-800">可信度 {reliability}%</span><span className="block rounded-full bg-slate-100 px-3 py-1 text-center text-xs text-slate-600">{verdictLabel[report.verdict] ?? "已完成"}</span></div></div></div><div className="mt-5 grid grid-cols-3 divide-x divide-slate-100 rounded-xl border border-slate-100 bg-slate-50/70 py-3"><div className="px-3 text-center"><Clock3 className="mx-auto text-teal-700" size={16}/><p className="mt-1 text-sm font-semibold">{speechStats.duration_min}<span className="ml-1 text-xs font-normal text-slate-500">分钟</span></p><p className="text-[11px] text-slate-400">面试时长</p></div><div className="px-3 text-center"><Volume2 className="mx-auto text-teal-700" size={16}/><p className="mt-1 text-sm font-semibold">{speechStats.words_per_min}<span className="ml-1 text-xs font-normal text-slate-500">字/分</span></p><p className="text-[11px] text-slate-400">表达节奏</p></div><div className="px-3 text-center"><MessageCircleMore className="mx-auto text-teal-700" size={16}/><p className="mt-1 text-sm font-semibold">{speechStats.followup_count}<span className="ml-1 text-xs font-normal text-slate-500">次</span></p><p className="text-[11px] text-slate-400">追问次数</p></div></div></header>

    <ReportCharts report={report}/>
    <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm"><div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-4"><div><h2 className="font-semibold text-slate-900">逐题复盘</h2><p className="mt-1 text-xs text-slate-500">答案、评价与关键反馈</p></div><button onClick={() => setOnlyWeak((value) => !value)} className={`rounded-full px-3 py-1.5 text-xs font-medium ${onlyWeak ? "bg-amber-100 text-amber-900" : "bg-slate-100 text-slate-600"}`}>{onlyWeak ? "仅看未达标" : "全部题目"}</button></div><div className="divide-y divide-slate-100">{filteredTurns.map((turn) => { const turnKey = turn.id ?? `turn-${turn.turn_index}`; const open = expanded.includes(turnKey); const evaluation = turn.evaluation ?? {}; const strengths = readTextList(turn.strengths ?? evaluation.strengths); const blindspots = readTextList(turn.blindspots ?? evaluation.blindspots); return <article key={turnKey} className="px-5 py-4"><button aria-expanded={open} onClick={() => toggleTurn(turnKey)} className="flex w-full items-start gap-3 text-left"><span className="mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-full bg-slate-100 text-xs font-semibold text-slate-600">{turn.turn_index}</span><span className="min-w-0 flex-1"><span className="block text-sm font-semibold leading-6 text-slate-800">{turn.question_text}</span><span className="mt-1 block text-xs text-slate-500">{turn.topic_label || topicLabel(turn.topic_key)}</span></span><span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${turn.score != null && turn.score >= 70 ? "bg-teal-50 text-teal-800" : "bg-amber-50 text-amber-800"}`}>{turn.score == null ? "待评分" : `${turn.score} 分`}</span><ChevronDown className={`mt-1 shrink-0 text-slate-400 transition ${open ? "rotate-180" : ""}`} size={16}/></button>{open && <div className="ml-10 mt-4 space-y-3"><div className="rounded-xl bg-slate-50 p-3"><p className="text-xs font-semibold text-slate-500">你的回答</p><p className="mt-1.5 whitespace-pre-wrap text-sm leading-6 text-slate-700">{turn.answer_text || "本题未提交文字回答。"}</p></div>{turn.followups?.length ? <div className="rounded-xl border border-slate-100 p-3"><p className="text-xs font-semibold text-slate-500">追问记录</p>{turn.followups.map((followup, index) => <p key={index} className="mt-2 text-sm leading-6 text-slate-700">{followup.question}{followup.answer ? <span className="mt-1 block text-slate-500">{followup.answer}</span> : null}</p>)}</div> : null}{strengths.length > 0 && <div><p className="text-xs font-semibold text-teal-800">做得好的地方</p><ul className="mt-1 space-y-1 text-sm text-slate-600">{strengths.map((value) => <li key={value}>· {value}</li>)}</ul></div>}{blindspots.length > 0 && <div><p className="text-xs font-semibold text-amber-800">还可以补足</p><ul className="mt-1 space-y-1 text-sm text-slate-600">{blindspots.map((value) => <li key={value}>· {value}</li>)}</ul></div>}{turn.reference_answer && <div className="rounded-xl border border-teal-100 bg-teal-50/50 p-3"><p className="text-xs font-semibold text-teal-800">参考思路</p><p className="mt-1 whitespace-pre-wrap text-sm leading-6 text-slate-700">{turn.reference_answer}</p></div>}{typeof evaluation.summary === "string" && <p className="text-sm leading-6 text-slate-600">{evaluation.summary}</p>}</div>}</article>; })}{!filteredTurns.length && <p className="px-5 py-8 text-center text-sm text-slate-400">没有符合筛选条件的题目。</p>}</div></section>

    {!!report.memory_updates?.length && <section className="rounded-2xl border border-teal-200 bg-teal-50/50 p-5"><h2 className="font-semibold text-slate-900">长期记忆更新</h2><p className="mt-1 text-xs text-slate-500">本次表现已沉淀为后续练习的参考</p><div className="mt-3 grid gap-2 sm:grid-cols-2">{report.memory_updates.map((update) => <div key={update.topic_key} className="rounded-xl border border-teal-100 bg-white p-3"><p className="text-sm font-medium text-slate-800">{update.topic_label || topicLabel(update.topic_key)}</p><p className="mt-1 text-xs leading-5 text-slate-500">{update.summary || `掌握度 ${update.before_score ?? "—"} → ${update.after_score ?? "—"}${update.delta != null ? `（${update.delta > 0 ? "+" : ""}${update.delta}）` : ""}`}</p></div>)}</div></section>}

    {realInterview && <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm"><div className="flex items-start justify-between gap-3"><div><h2 className="font-semibold text-slate-900">面后考点确认</h2><p className="mt-1 text-xs leading-5 text-slate-500">勾选实际聊到的主题，帮助后续复盘校准重点。</p></div>{saved && <span className="inline-flex items-center gap-1 rounded-full bg-teal-50 px-2.5 py-1 text-xs font-medium text-teal-800"><Check size={13}/>已保存</span>}</div><div className="mt-4 flex flex-wrap gap-2">{Array.from(new Set(checklistTopics)).map((topic) => <label key={topic} className={`inline-flex cursor-pointer items-center gap-2 rounded-full border px-3 py-2 text-xs ${askedTopics.includes(topic) ? "border-teal-300 bg-teal-50 text-teal-900" : "border-slate-200 text-slate-600"}`}><input className="accent-teal-700" type="checkbox" checked={askedTopics.includes(topic)} onChange={(event) => { setSaved(false); setAskedTopics((current) => event.target.checked ? [...current, topic] : current.filter((item) => item !== topic)); }}/>{topic}</label>)}</div><textarea aria-label="面试补充记录" value={notes} onChange={(event) => { setNotes(event.target.value); setSaved(false); }} maxLength={2000} placeholder="补充现场问题、追问或值得记下的细节…" className="mt-4 min-h-24 w-full rounded-xl border border-slate-200 p-3 text-sm leading-6 outline-none focus:border-teal-600 focus:ring-2 focus:ring-teal-100"/><div className="mt-3 flex items-center justify-between"><span className="text-xs text-slate-400">{notes.length}/2000</span><button disabled={saving} onClick={() => void saveChecklist()} className="rounded-lg bg-[#0f3d3e] px-4 py-2 text-xs font-semibold text-white hover:bg-[#164f4f] disabled:opacity-60">{saving ? "保存中…" : "保存面后记录"}</button></div></section>}
  </main>;
}
