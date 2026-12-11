"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowUpRight, BookOpen, CircleHelp, LoaderCircle } from "lucide-react";
import Drawer from "@/components/ui/Drawer";
import { Button, StatusAlert } from "@/components/ui/Primitives";
import { apiRequest } from "@/lib/api";
import { formatShortDate, topicLabel } from "@/lib/format";
import type { NodeDetailPayload } from "@/lib/types";

export default function NodeInspectorDrawer({ topicKey, onClose }: { topicKey: string | null; onClose: () => void }) {
  const [detail, setDetail] = useState<NodeDetailPayload | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!topicKey) return;
    let active = true;
    setDetail(null);
    setError("");
    apiRequest<NodeDetailPayload>(`/dashboard/graph/node/${encodeURIComponent(topicKey)}`)
      .then((data) => { if (active) setDetail(data); })
      .catch((err: unknown) => { if (active) setError(err instanceof Error ? err.message : "暂时无法读取能力详情"); });
    return () => { active = false; };
  }, [topicKey]);

  return <Drawer open={Boolean(topicKey)} title={detail?.state.topic_label ?? topicLabel(topicKey ?? "")} subtitle={detail?.state.domain_group ?? "能力详情"} onClose={onClose}>
    {!topicKey ? null : error ? <StatusAlert>{error}</StatusAlert> : !detail ? <div className="flex items-center gap-2 py-10 text-sm text-slate-500"><LoaderCircle className="animate-spin" size={16} />正在整理能力档案</div> : <div className="space-y-6">
      <section className="rounded-2xl bg-[#0F3D3E] p-5 text-white">
        <div className="flex items-end justify-between"><div><p className="text-sm text-white/70">当前掌握度</p><p className="mt-2 text-4xl font-semibold tabular-nums">{Math.round(detail.state.mastery_score)}<span className="ml-1 text-base font-normal text-white/65">分</span></p></div><div className="text-right text-xs text-white/70">信心度<br /><span className="mt-1 inline-block text-lg font-medium text-white">{Math.round(detail.state.confidence * 100)}%</span></div></div>
        <div className="mt-4 h-1.5 overflow-hidden rounded-full bg-white/20"><div className="h-full rounded-full bg-emerald-300" style={{ width: `${Math.max(0, Math.min(100, detail.state.mastery_score))}%` }} /></div>
      </section>
      <div className="grid grid-cols-2 gap-3"><div className="rounded-xl border border-slate-200 p-3"><p className="text-xs text-slate-500">待解决问题</p><p className="mt-1 text-xl font-semibold text-slate-900">{detail.issues.filter((issue) => issue.status === "open").length}</p></div><div className="rounded-xl border border-slate-200 p-3"><p className="text-xs text-slate-500">下次复习</p><p className="mt-1 text-sm font-semibold text-slate-900">{detail.state.next_review_at ? formatShortDate(detail.state.next_review_at) : "尚未安排"}</p></div></div>
      <section><h3 className="mb-3 text-sm font-semibold text-slate-900">近期回答原话</h3>{detail.recent_observations.length ? <div className="space-y-2">{detail.recent_observations.slice(0, 4).map((observation) => <blockquote key={observation.id} className="rounded-xl border-l-2 border-teal-500 bg-slate-50 px-3.5 py-3 text-sm leading-6 text-slate-700">“{observation.quote}”<footer className="mt-2 text-xs text-slate-400">{formatShortDate(observation.observed_at)} · {Math.round(observation.score * 100)} 分</footer></blockquote>)}</div> : <p className="text-sm text-slate-500">还没有可引用的回答记录。</p>}</section>
      {detail.issues.length > 0 && <section><h3 className="mb-3 text-sm font-semibold text-slate-900">待处理提示</h3><div className="space-y-2">{detail.issues.map((issue) => <div key={issue.issue_key} className="flex gap-2 rounded-xl bg-amber-50 p-3 text-sm text-amber-900"><CircleHelp className="mt-0.5 shrink-0" size={16} /><span>{issue.title}</span></div>)}</div></section>}
      <section><h3 className="mb-3 text-sm font-semibold text-slate-900">关联简历</h3>{detail.related_resumes.length ? detail.related_resumes.map((resume) => <Link key={resume.id} href="/resumes" className="mb-2 flex items-center gap-2 rounded-xl border border-slate-200 p-3 text-sm text-slate-700 hover:border-teal-300"><BookOpen size={15} />{resume.title}<span className="ml-auto text-xs text-slate-400">第 {resume.version} 版</span></Link>) : <p className="text-sm text-slate-500">暂无关联简历</p>}</section>
      <Link href={`/interviews?focus=${encodeURIComponent(topicKey)}`}><Button variant="brand" className="w-full">练习这个能力 <ArrowUpRight size={15} /></Button></Link>
    </div>}
  </Drawer>;
}
