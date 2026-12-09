"use client";

import { AlertCircle, Copy, FilePlus2, FileText, Trash2 } from "lucide-react";
import Link from "next/link";
import React, { useCallback, useEffect, useState } from "react";

import { ApiError, apiRequest } from "@/lib/api";
import { clearAuthSession, loadAuthSession } from "@/lib/auth";
import { RESUME_TEMPLATES } from "@/components/resume/templates";
import type { ResumeRecord } from "@/lib/resume-schema";
import { useRouter } from "next/navigation";

export default function ResumeListPage() {
  const router = useRouter();
  const [resumes, setResumes] = useState<ResumeRecord[]>([]);
  const [busy, setBusy] = useState(true);
  const [busyId, setBusyId] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    const token = loadAuthSession()?.access_token;
    if (!token) { router.replace("/login"); return; }
    setBusy(true);
    try {
      setResumes(await apiRequest<ResumeRecord[]>("/resumes", { accessToken: token }));
      setError("");
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) { clearAuthSession(); router.replace("/login"); return; }
      setError(cause instanceof Error ? cause.message : "简历列表暂时不可用");
    } finally { setBusy(false); }
  }, [router]);

  useEffect(() => { void load(); }, [load]);

  async function duplicate(id: string) {
    const token = loadAuthSession()?.access_token;
    if (!token) { router.replace("/login"); return; }
    setBusyId(id); setError("");
    try {
      const copy = await apiRequest<ResumeRecord>(`/resumes/${id}/duplicate`, { method: "POST", accessToken: token });
      router.push(`/resumes/${copy.id}`);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "复制简历失败"); }
    finally { setBusyId(""); }
  }

  async function remove(id: string) {
    const token = loadAuthSession()?.access_token;
    if (!token) { router.replace("/login"); return; }
    setBusyId(id); setError("");
    try {
      await apiRequest<{ deleted: boolean }>(`/resumes/${id}`, { method: "DELETE", accessToken: token });
      setResumes((current) => current.filter((resume) => resume.id !== id));
    } catch (cause) { setError(cause instanceof Error ? cause.message : "删除简历失败"); }
    finally { setBusyId(""); }
  }

  return (
    <div className="workspace-page resume-list-page">
      <div className="workspace-compact-bar">
        <div className="workspace-compact-heading">
          <h1>简历版本库</h1>
          <span>共 {resumes.length} 份版本 · 支持按岗位定制与 A4 PDF 导出</span>
        </div>
        <div className="workspace-compact-actions">
          <Link className="button button-quiet" href="/templates">浏览模板</Link>
          <Link className="button button-primary" href="/resumes/new"><FilePlus2 size={15} />新建简历</Link>
        </div>
      </div>
      {error && <div className="resume-error-banner" role="alert"><AlertCircle size={15} />{error}</div>}
      {busy ? <div className="resume-list-state" role="status">正在载入你的简历…</div> : resumes.length ? (
        <div className="resume-list-grid">{resumes.map((resume) => <article className="resume-list-card" key={resume.id}>
          <div className="resume-list-card-icon"><FileText size={19} /></div>
          <div className="resume-list-card-main"><div><Link href={`/resumes/${resume.id}`}><h2>{resume.title}</h2></Link>{resume.is_primary && <span className="resume-primary-badge">主简历</span>}</div><p>{RESUME_TEMPLATES[resume.template_id]?.name ?? resume.template_id} · v{resume.version}{resume.target_job ? ` · ${resume.target_job.company} ${resume.target_job.title}` : " · 尚未绑定目标岗位"}</p><span>待审阅建议 {resume.pending_suggestions_count ?? 0} 条</span></div>
          <div className="resume-list-card-actions"><Link className="button button-quiet" href={`/resumes/${resume.id}`}>继续编辑</Link><button aria-label={`复制${resume.title}`} disabled={busyId === resume.id} onClick={() => void duplicate(resume.id)} type="button"><Copy size={14} /></button><button aria-label={`删除${resume.title}`} disabled={busyId === resume.id} onClick={() => void remove(resume.id)} type="button"><Trash2 size={14} /></button></div>
        </article>)}</div>
      ) : <section className="resume-list-empty"><span><FileText size={24} /></span><h2>先建一份你的简历</h2><p>选择一套版式，补全经历后即可预览并导出 PDF。</p><Link className="button button-primary" href="/resumes/new">创建第一份简历<FilePlus2 size={15} /></Link></section>}
    </div>
  );
}
