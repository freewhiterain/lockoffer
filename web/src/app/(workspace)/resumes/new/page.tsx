"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import React, { useEffect, useState } from "react";
import AppSelect from "@/components/ui/AppSelect";
import { Button, StatusAlert } from "@/components/ui/Primitives";
import { apiRequest } from "@/lib/api";
import type { JobItem, ResumeItem } from "@/lib/types";
import { EMPTY_RESUME_CONTENT, RESUME_TEMPLATES } from "@/components/resumes/templates";

export default function NewResumePage() {
  const router = useRouter();
  const [initial, setInitial] = useState("atelier-clean");
  const [title, setTitle] = useState("我的简历"); const [template, setTemplate] = useState(initial); const [job, setJob] = useState(""); const [jobs, setJobs] = useState<JobItem[]>([]); const [saving, setSaving] = useState(false); const [error, setError] = useState("");
  useEffect(() => { const value = new URLSearchParams(window.location.search).get("template") ?? "atelier-clean"; if (RESUME_TEMPLATES.some((item) => item.id === value)) { setInitial(value); setTemplate(value); } }, []);
  useEffect(() => { apiRequest<JobItem[] | { items: JobItem[] }>("/jobs").then((data) => setJobs(Array.isArray(data) ? data : data.items)).catch(() => setJobs([])); }, []);
  async function submit(event: React.FormEvent) { event.preventDefault(); setSaving(true); setError(""); try { const created = await apiRequest<ResumeItem>("/resumes", { method: "POST", body: JSON.stringify({ title: title.trim() || "我的简历", template_id: template, target_job_id: job || null, content_json: EMPTY_RESUME_CONTENT, style_config: { font_family: "noto-sans", font_size_pt: 10, line_height: 1.42, page_margin_mm: 14, accent_color: "#0F3D3E", smart_one_page: true } }) }); router.push(`/resumes/${created.id}`); } catch (e) { setError(e instanceof Error ? e.message : "创建失败"); setSaving(false); } }
  return <main className="mx-auto max-w-3xl px-5 py-8 xl:px-8"><Link href="/resumes" className="text-sm text-slate-500 hover:text-slate-800">← 返回我的简历</Link><div className="mt-5"><p className="text-sm font-medium text-[#0f766e]">开始整理经历</p><h1 className="mt-1 text-2xl font-semibold">新建简历</h1><p className="mt-2 text-sm text-slate-500">先设置标题和版式，内容之后可以随时补充。</p></div><form onSubmit={submit} className="mt-6 space-y-5 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm"><label className="block"><span className="mb-2 block text-sm font-medium text-slate-700">简历标题</span><input maxLength={120} required value={title} onChange={(e) => setTitle(e.target.value)} className="h-11 w-full rounded-xl border border-slate-200 px-3.5 text-sm outline-none focus:border-emerald-600 focus:ring-2 focus:ring-emerald-500/15" placeholder="例如：后端研发 · 社招版"/></label><div><span className="mb-2 block text-sm font-medium text-slate-700">选择模板</span><AppSelect value={template} options={RESUME_TEMPLATES.map((item) => ({ value: item.id, label: `${item.name} · ${item.category}` }))} onChange={setTemplate}/><p className="mt-2 text-xs text-slate-500">{RESUME_TEMPLATES.find((item) => item.id === template)?.description}</p></div><div><span className="mb-2 block text-sm font-medium text-slate-700">目标岗位 <span className="font-normal text-slate-400">· 可选</span></span><AppSelect value={job} options={[{ value: "", label: "暂不绑定岗位" }, ...jobs.map((item) => ({ value: item.id, label: `${item.company} · ${item.title}` }))]} onChange={setJob}/></div>{error && <StatusAlert>{error}</StatusAlert>}<div className="flex justify-end gap-2 border-t border-slate-100 pt-4"><Link href="/resumes"><Button variant="secondary">取消</Button></Link><Button type="submit" variant="brand" disabled={saving}>{saving ? "正在创建…" : "创建并开始编辑"}</Button></div></form></main>;
}
