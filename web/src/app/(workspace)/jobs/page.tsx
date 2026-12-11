"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { ArrowUpRight, BriefcaseBusiness, Building2, Search, Sparkles, Trash2 } from "lucide-react";
import Modal from "@/components/ui/Modal";
import { Button, EmptyState, Spinner, StatusAlert } from "@/components/ui/Primitives";
import { apiRequest } from "@/lib/api";
import { topicLabel } from "@/lib/format";
import type { JobItem } from "@/lib/types";

type Requirement = { topic_key?: string; label?: string; requirement?: string; text?: string; skill_tag?: string };
type ParseResult = Omit<Partial<JobItem>, "parsed_requirements"> & { parsed_requirements?: Requirement[] };
const inputClass = "w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-sm text-slate-900 outline-none transition focus:border-teal-600 focus:ring-2 focus:ring-teal-600/15 placeholder:text-slate-400";
const roleName = (value: string) => ({ backend: "后端研发", frontend: "前端研发", algorithm: "算法 / AI", data: "数据分析", pm: "产品经理", ops: "运营增长", design: "产品设计" }[value] ?? topicLabel(value));

export default function JobsPage() {
  const [jobs, setJobs] = useState<JobItem[]>([]);
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<"text" | "url">("text");
  const [rawText, setRawText] = useState("");
  const [sourceUrl, setSourceUrl] = useState("");
  const [preview, setPreview] = useState<ParseResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const loadJobs = useCallback(async () => {
    setLoading(true);
    try {
      const response = await apiRequest<{ items: JobItem[] } | JobItem[]>(`/jobs?page=1&page_size=100`);
      setJobs(Array.isArray(response) ? response : response.items ?? []);
      setError("");
    } catch (err) { setError(err instanceof Error ? err.message : "岗位列表暂时无法加载"); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => { void loadJobs(); }, [loadJobs]);
  const filtered = useMemo(() => {
    const needle = query.trim().toLocaleLowerCase();
    return needle ? jobs.filter((job) => `${job.company} ${job.title} ${job.city}`.toLocaleLowerCase().includes(needle)) : jobs;
  }, [jobs, query]);

  async function parseJob() {
    setBusy(true); setError(""); setMessage("");
    try {
      const result = await apiRequest<ParseResult>("/jobs/parse", { method: "POST", body: JSON.stringify(mode === "text" ? { raw_text: rawText, source_url: null } : { raw_text: null, source_url: sourceUrl }) });
      setPreview(result);
    } catch (err) { setError(err instanceof Error ? err.message : "解析失败，请检查招聘信息后重试"); }
    finally { setBusy(false); }
  }

  async function saveJob(job: ParseResult) {
    setBusy(true); setError("");
    try {
      if (!job.id) throw new Error("解析结果缺少岗位编号，请重新解析后再加入看板");
      await apiRequest("/applications", { method: "POST", body: JSON.stringify({ job_id: job.id, stage: "wishlist" }) });
      setPreview(null); setMessage(`${job.company || "岗位"} · ${job.title || ""} 已加入投递看板`);
      await loadJobs();
    } catch (err) { setError(err instanceof Error ? err.message : "保存岗位失败"); }
    finally { setBusy(false); }
  }

  async function addToBoard(job: JobItem) {
    try {
      await apiRequest("/applications", { method: "POST", body: JSON.stringify({ job_id: job.id, stage: "wishlist" }) });
      setMessage(`${job.company} · ${job.title} 已加入投递看板`);
    } catch (err) { setError(err instanceof Error ? err.message : "加入看板失败"); }
  }

  async function deleteJob(job: JobItem) {
    try { await apiRequest(`/jobs/${job.id}`, { method: "DELETE" }); setJobs((current) => current.filter((item) => item.id !== job.id)); }
    catch (err) { setError(err instanceof Error ? err.message : "删除岗位失败"); }
  }

  const requirements = (job: ParseResult | JobItem) => (job.parsed_requirements ?? []).map((raw) => { const item = raw as Requirement; return item.label || item.requirement || item.text || item.skill_tag || (item.topic_key ? topicLabel(item.topic_key) : ""); }).filter(Boolean);

  return (
    <main className="mx-auto max-w-[1440px] space-y-7 px-4 py-6 sm:px-6 lg:px-8">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div><p className="text-sm font-medium text-teal-700">岗位收件箱</p><h1 className="mt-1 text-3xl font-semibold tracking-tight text-slate-950">找到值得投入的机会</h1><p className="mt-2 text-sm text-slate-500">解析职位要求，整理成下一步行动。</p></div>
        <div className="rounded-2xl border border-teal-900/10 bg-teal-900/[0.03] px-4 py-3 text-right"><p className="text-xs text-slate-500">已收藏岗位</p><p className="mt-0.5 text-2xl font-semibold tabular-nums text-teal-900">{jobs.length}</p></div>
      </header>

      {error && <StatusAlert>{error}</StatusAlert>}{message && <StatusAlert tone="success">{message}</StatusAlert>}

      <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm shadow-slate-900/[0.03]">
        <div className="grid lg:grid-cols-[0.8fr_1.2fr]">
          <div className="bg-[#0f3d3e] p-6 text-white sm:p-8"><div className="flex h-10 w-10 items-center justify-center rounded-xl bg-white/10"><Sparkles size={19}/></div><h2 className="mt-5 text-xl font-semibold">把 JD 变成准备清单</h2><p className="mt-2 max-w-sm text-sm leading-6 text-teal-50/75">粘贴招聘信息或输入链接，快速提取岗位重点与能力要求。</p><div className="mt-8 flex items-center gap-2 text-xs text-teal-50/60"><span className="h-1.5 w-1.5 rounded-full bg-emerald-300"/>解析结果可编辑后再保存</div></div>
          <div className="p-5 sm:p-7">
            <div className="inline-flex rounded-xl bg-slate-100 p-1" role="tablist" aria-label="职位来源">
              {[{ id: "text", label: "粘贴文本" }, { id: "url", label: "招聘链接" }].map((item) => <button key={item.id} aria-selected={mode === item.id} className={`rounded-lg px-3.5 py-2 text-sm transition ${mode === item.id ? "bg-white font-medium text-teal-900 shadow-sm" : "text-slate-500 hover:text-slate-800"}`} onClick={() => setMode(item.id as "text" | "url")} role="tab" type="button">{item.label}</button>)}
            </div>
            {mode === "text" ? <textarea className={`${inputClass} mt-4 min-h-36 resize-y leading-6`} onChange={(event) => setRawText(event.target.value)} placeholder="粘贴岗位描述、职责与任职要求…" value={rawText}/> : <input className={`${inputClass} mt-4 h-12`} onChange={(event) => setSourceUrl(event.target.value)} placeholder="https://company.com/careers/role" type="url" value={sourceUrl}/>}
            <div className="mt-4 flex flex-wrap items-center justify-between gap-3"><p className="text-xs text-slate-400">解析后可预览，再决定是否加入看板</p><Button disabled={busy || (mode === "text" ? rawText.trim().length < 30 : sourceUrl.trim().length < 8)} onClick={() => void parseJob()} variant="brand">{busy ? "正在解析…" : "解析并预览"}</Button></div>
          </div>
        </div>
      </section>

      <section className="space-y-4">
        <div className="flex flex-wrap items-end justify-between gap-4"><div><h2 className="text-xl font-semibold text-slate-950">已收藏岗位</h2><p className="mt-1 text-sm text-slate-500">逐个比较要求，选择合适的准备路径。</p></div><label className="relative block w-full sm:w-72"><Search className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" size={16}/><input className={`${inputClass} pl-9`} onChange={(event) => setQuery(event.target.value)} placeholder="搜索公司、岗位" value={query}/></label></div>
        {loading ? <Spinner label="正在读取已收藏岗位"/> : filtered.length === 0 ? <EmptyState icon={<BriefcaseBusiness size={20}/>} title={query ? "没有找到匹配岗位" : "收件箱还没有岗位"} description={query ? "试试公司名、职位名或城市。" : "从上方粘贴 JD 或招聘链接开始整理。"}/> : <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{filtered.map((job) => <article className="group flex min-h-72 flex-col rounded-2xl border border-slate-200 bg-white p-5 transition hover:border-teal-900/25 hover:shadow-md hover:shadow-slate-900/[0.04]" key={job.id}>
          <div className="flex items-start justify-between gap-3"><div className="flex min-w-0 items-center gap-3"><span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-teal-50 text-lg font-semibold text-teal-900">{job.company?.slice(0, 1) || <Building2 size={18}/>}</span><div className="min-w-0"><p className="truncate font-semibold text-slate-900">{job.company}</p><p className="mt-0.5 truncate text-xs text-slate-500">{job.city || "城市待确认"} <span className="mx-1 text-slate-300">·</span> {job.salary_range || "薪资面议"}</p></div></div><div className="flex items-center gap-2"><span className="rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-medium text-slate-600">{job.employment_type === "campus" ? "校招" : job.employment_type === "intern" ? "实习" : "全职"}</span><button aria-label={`删除 ${job.company} ${job.title}`} className="rounded-lg p-2 text-slate-400 transition hover:bg-rose-50 hover:text-rose-600" onClick={() => void deleteJob(job)} type="button"><Trash2 size={15}/></button></div></div>
          <h3 className="mt-5 line-clamp-2 text-lg font-semibold leading-snug text-slate-900">{job.title}</h3><p className="mt-1 text-sm text-slate-500">{roleName(job.role_category)}</p>
          <div className="mt-4 flex min-h-7 flex-wrap gap-1.5">{requirements(job).map((label, index) => <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] text-slate-600" key={`${label}-${index}`}>{label}</span>)}</div>
          <div className="mt-auto grid grid-cols-3 gap-2 border-t border-slate-100 pt-4"><Link className="inline-flex items-center justify-center gap-1 whitespace-nowrap rounded-lg bg-teal-50 px-2 py-2 text-xs font-medium text-teal-900 hover:bg-teal-100" href={`/resumes?job_id=${job.id}`}>定制简历 <ArrowUpRight size={13}/></Link><Link className="inline-flex items-center justify-center gap-1 whitespace-nowrap rounded-lg bg-slate-50 px-2 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100" href={`/interviews?job_id=${job.id}`}>针对模拟 <ArrowUpRight size={13}/></Link><button className="whitespace-nowrap rounded-lg bg-slate-50 px-2 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100" onClick={() => void addToBoard(job)} type="button">加入看板</button></div>
        </article>)}</div>}
      </section>

      <Modal open={Boolean(preview)} title="确认岗位信息" subtitle="解析结果已整理好，核对后即可加入投递看板。" onClose={() => setPreview(null)} maxWidthClass="max-w-xl" footer={<><Button onClick={() => setPreview(null)} variant="secondary">稍后处理</Button><Button disabled={busy} onClick={() => preview && void saveJob(preview)} variant="brand">加入投递看板</Button></>}>
        {preview && <div className="space-y-5"><div className="rounded-xl bg-teal-50/70 p-4"><p className="text-sm font-medium text-teal-800">{preview.company || "公司待识别"}</p><h3 className="mt-1 text-xl font-semibold text-slate-950">{preview.title || "职位名称待识别"}</h3><p className="mt-2 text-sm text-slate-500">{preview.city || "城市待确认"} <span className="mx-1">·</span> {preview.salary_range || "薪资面议"}</p></div><div><p className="text-xs font-semibold text-slate-500">岗位要求</p><div className="mt-2 flex flex-wrap gap-2">{requirements(preview).length ? requirements(preview).map((label, index) => <span key={`${label}-${index}`} className="rounded-full border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-700">{label}</span>) : <p className="text-sm text-slate-400">暂未识别到具体要求</p>}</div></div></div>}
      </Modal>
    </main>
  );
}
