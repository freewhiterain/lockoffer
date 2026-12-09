"use client";

import { BriefcaseBusiness, BriefcasePlus, FileText, Link2, LoaderCircle, Search, Sparkles, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import React, { useCallback, useEffect, useMemo, useState, type FormEvent, type ClipboardEvent } from "react";

import { ApiError, apiRequest } from "@/lib/api";
import { loadAuthSession } from "@/lib/auth";
import type { JobCard } from "@/lib/career";

export default function JobInboxPage() {
  const router = useRouter();
  const [token, setToken] = useState<string | null>(null);
  const [jobs, setJobs] = useState<JobCard[]>([]);
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<"text" | "url">("text");
  const [rawText, setRawText] = useState("");
  const [sourceUrl, setSourceUrl] = useState("");
  const [preview, setPreview] = useState<JobCard | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadJobs = useCallback(async (accessToken: string, search = "") => {
    setLoading(true);
    try {
      const suffix = new URLSearchParams({ page: "1", page_size: "100" });
      if (search.trim()) suffix.set("q", search.trim());
      const result = await apiRequest<{ items: JobCard[]; total: number }>(`/jobs?${suffix}`, {
        accessToken,
      });
      setJobs(result.items);
      setError(null);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "JD 列表读取失败，请稍后重试");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const session = loadAuthSession();
    if (!session) {
      router.replace("/login");
      setLoading(false);
      return;
    }
    setToken(session.access_token);
    void loadJobs(session.access_token);
  }, [loadJobs, router]);

  const filteredJobs = useMemo(() => {
    const search = query.trim().toLocaleLowerCase();
    if (!search) return jobs;
    return jobs.filter((job) => `${job.company} ${job.title} ${job.city ?? ""}`.toLocaleLowerCase().includes(search));
  }, [jobs, query]);

  const parse = useCallback(async (payload: { raw_text: string } | { source_url: string }) => {
    if (!token || busy) return;
    setBusy(true);
    setError(null);
    try {
      const result = await apiRequest<JobCard & { cached?: boolean }>("/jobs/parse", {
        method: "POST",
        accessToken: token,
        body: JSON.stringify(payload),
      });
      setPreview(result);
      await loadJobs(token, query);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "JD 解析失败，请调整内容后重试");
    } finally {
      setBusy(false);
    }
  }, [busy, loadJobs, query, token]);

  function handlePaste(event: ClipboardEvent<HTMLTextAreaElement>) {
    const pasted = event.clipboardData.getData("text").trim();
    if (!pasted) return;
    event.preventDefault();
    if (/^https?:\/\//i.test(pasted)) {
      setMode("url");
      setSourceUrl(pasted);
      void parse({ source_url: pasted });
    } else {
      setMode("text");
      setRawText(pasted);
      void parse({ raw_text: pasted });
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (mode === "url") {
      await parse({ source_url: sourceUrl.trim() });
    } else {
      await parse({ raw_text: rawText.trim() });
    }
  }

  async function addToBoard(job: JobCard) {
    if (!token) return;
    setBusy(true);
    try {
      await apiRequest("/applications", {
        method: "POST",
        accessToken: token,
        body: JSON.stringify({ job_id: job.id, stage: "wishlist" }),
      });
      router.push("/board");
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "加入投递看板失败");
      setPreview(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="career-page jobs-page">
      <section aria-labelledby="jd-ingest-title" className="jd-ingest-card">
        <div className="jd-ingest-copy">
          <span className="jd-ingest-icon"><Sparkles size={18} /></span>
          <div>
            <h2 id="jd-ingest-title">粘贴 JD 文本 / 招聘链接，一键整理</h2>
            <p>招聘链接会经过安全检查。需要登录的页面可直接复制职位描述。</p>
          </div>
          <span className="career-heading-mark" style={{ marginLeft: "auto" }}><BriefcaseBusiness size={15} />{jobs.length} 个机会</span>
        </div>
        <div aria-label="输入方式" className="jd-source-switch" role="group">
          <button aria-pressed={mode === "text"} className={mode === "text" ? "is-active" : ""} onClick={() => setMode("text")} type="button"><FileText size={14} />粘贴文本</button>
          <button aria-pressed={mode === "url"} className={mode === "url" ? "is-active" : ""} onClick={() => setMode("url")} type="button"><Link2 size={14} />招聘链接</button>
        </div>
        <form className="jd-ingest-form" onSubmit={(event) => void handleSubmit(event)}>
          {mode === "text" ? (
            <textarea
              aria-label="粘贴 JD 文本"
              onChange={(event) => setRawText(event.target.value)}
              onPaste={handlePaste}
              placeholder="粘贴完整招聘描述…（Ctrl+V 后会自动解析预览）"
              rows={4}
              value={rawText}
            />
          ) : (
            <input
              aria-label="招聘链接"
              onChange={(event) => setSourceUrl(event.target.value)}
              placeholder="https://careers.example.com/jobs/…"
              type="url"
              value={sourceUrl}
            />
          )}
          <div className="jd-ingest-footer">
            <span>建议包含岗位职责、任职要求与工作地点</span>
            <button className="button button-primary" disabled={busy} type="submit">
              {busy ? <LoaderCircle className="career-spinner" size={15} /> : <Sparkles size={15} />}
              {busy ? "正在整理" : "解析并预览"}
            </button>
          </div>
        </form>
      </section>

      {error && <p className="career-error" role="alert">{error}</p>}

      <section className="jd-inbox-section">
        <div className="career-section-heading">
          <div><h2>已收藏的岗位</h2></div>
          <label className="career-search"><Search size={15} /><input aria-label="搜索岗位" onChange={(event) => setQuery(event.target.value)} placeholder="搜索公司、岗位" value={query} /></label>
        </div>
        {loading ? <div className="career-loading" role="status">正在载入 JD 收件箱…</div> : filteredJobs.length ? (
          <div className="jd-card-grid">
            {filteredJobs.map((job) => (
              <JobOpportunityCard key={job.id} job={job} onAdd={() => void addToBoard(job)} />
            ))}
          </div>
        ) : (
          <div className="career-empty"><span><BriefcaseBusiness size={20} /></span><h3>{query ? "没有匹配的岗位" : "先收下一份值得准备的 JD"}</h3><p>{query ? "试试其他关键词。" : "粘贴招聘描述或安全的公开链接，LockOffer 会帮你整理核心要求。"}</p></div>
        )}
      </section>

      {preview && (
        <div className="career-modal-backdrop" onClick={() => setPreview(null)}>
          <section aria-label="JD 解析预览" aria-modal="true" className="jd-preview-modal" onClick={(event) => event.stopPropagation()} role="dialog">
            <header><div><p className="workspace-eyebrow">PARSE PREVIEW</p><h2>{preview.company} · {preview.title}</h2></div><button aria-label="关闭解析预览" onClick={() => setPreview(null)} type="button"><X size={16} /></button></header>
            <p className="jd-preview-meta">{preview.city ?? "地点待补充"} · {preview.salary_range ?? "薪资待补充"} · {preview.employment_type === "campus" ? "校园招聘" : "社会招聘"}</p>
            <h3>核心要求</h3>
            <ul>{preview.parsed_requirements.slice(0, 8).map((item, index) => <li key={`${item.skill_tag}-${index}`}><span>{item.must_have ? "必备" : "加分"}</span>{item.text}</li>)}</ul>
            <div className="jd-preview-actions"><button className="button button-secondary" onClick={() => setPreview(null)} type="button">稍后处理</button><button className="button button-primary" disabled={busy} onClick={() => void addToBoard(preview)} type="button"><BriefcasePlus size={15} />加入投递看板</button></div>
          </section>
        </div>
      )}
    </div>
  );
}

const ROLE_CATEGORY_LABELS: Record<string, string> = {
  backend: "后端研发",
  frontend: "前端研发",
  fullstack: "全栈研发",
  ai_agent: "AI Agent / 大模型",
  algorithm: "算法研发",
  data: "数据研发",
  pm: "产品经理",
  ops: "运营与增长",
  design: "产品设计",
  qa: "测试开发",
  infra: "基础架构",
  mobile: "移动端研发",
};

function JobOpportunityCard({ job, onAdd }: { job: JobCard; onAdd: () => void }) {
  const chips = job.parsed_requirements
    .map((item) => (item.skill_tag?.trim() || item.text?.trim() || "").slice(0, 18))
    .filter(Boolean)
    .slice(0, 4);
  const roleLabel = ROLE_CATEGORY_LABELS[job.role_category] ?? job.role_category;
  return (
    <article className="jd-opportunity-card">
      <div className="jd-card-heading"><div className="jd-company-mark">{job.company.slice(0, 1)}</div><div><h3>{job.company}</h3><span>{job.city ?? "地点待补充"} · {job.salary_range ?? "薪资面议"}</span></div><span className="job-type-pill">{job.employment_type === "campus" ? "校招" : "全职"}</span></div>
      <h4>{job.title}</h4>
      <p className="jd-role-category">{roleLabel}</p>
      {chips.length > 0 && (
        <div className="jd-skill-chips">
          {chips.map((label, index) => <span key={`${label}-${index}`}>{label}</span>)}
        </div>
      )}
      <div className="jd-card-actions">
        <Link href={`/resumes/new?job_id=${encodeURIComponent(job.id)}`}><FileText size={13} />按此 JD 定制简历</Link>
        <Link href={`/interviews?job_id=${encodeURIComponent(job.id)}`}><Sparkles size={13} />针对性模拟面</Link>
        <button onClick={onAdd} type="button"><BriefcasePlus size={13} />加入看板</button>
      </div>
    </article>
  );
}
