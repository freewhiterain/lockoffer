"use client";

import { AlertCircle } from "lucide-react";
import { useParams, useRouter } from "next/navigation";
import React, { useEffect, useState } from "react";

import { ResumeStudio } from "@/components/resume/ResumeStudio";
import { ApiError, apiDownload, apiRequest } from "@/lib/api";
import { clearAuthSession, loadAuthSession } from "@/lib/auth";
import type { JdMatchResult, JdRealGapItem, ResumeAiReviewRequest, ResumeAiReviewResult } from "@/lib/resume-ai";
import type { ResumeRecord, ResumeRevisionRecord, ResumeSavePayload } from "@/lib/resume-schema";

export default function ResumeEditorPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [resume, setResume] = useState<ResumeRecord | null>(null);
  const [revisions, setRevisions] = useState<ResumeRevisionRecord[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    const token = loadAuthSession()?.access_token;
    if (!token) { router.replace("/login"); return () => { cancelled = true; }; }
    Promise.all([
      apiRequest<ResumeRecord>(`/resumes/${id}`, { accessToken: token }),
      apiRequest<ResumeRevisionRecord[]>(`/resumes/${id}/revisions`, { accessToken: token }),
    ]).then(([record, history]) => {
      if (!cancelled) { setResume(record); setRevisions(history); }
    }).catch((cause: unknown) => {
      if (cause instanceof ApiError && cause.status === 401) { clearAuthSession(); router.replace("/login"); return; }
      if (!cancelled) setError(cause instanceof Error ? cause.message : "简历加载失败");
    });
    return () => { cancelled = true; };
  }, [id, router]);

  async function save(payload: ResumeSavePayload): Promise<ResumeRecord> {
    const token = loadAuthSession()?.access_token;
    if (!token) throw new Error("登录状态已失效，请重新登录");
    const updated = await apiRequest<ResumeRecord>(`/resumes/${id}`, { method: "PATCH", accessToken: token, body: JSON.stringify(payload) });
    setResume(updated);
    const history = await apiRequest<ResumeRevisionRecord[]>(`/resumes/${id}/revisions`, { accessToken: token });
    setRevisions(history);
    return updated;
  }

  async function restore(revisionId: string): Promise<ResumeRecord> {
    const token = loadAuthSession()?.access_token;
    if (!token) throw new Error("登录状态已失效，请重新登录");
    const updated = await apiRequest<ResumeRecord>(`/resumes/${id}/revisions/${revisionId}/restore`, { method: "POST", accessToken: token });
    setResume(updated);
    setRevisions(await apiRequest<ResumeRevisionRecord[]>(`/resumes/${id}/revisions`, { accessToken: token }));
    return updated;
  }

  async function exportPdf() {
    const token = loadAuthSession()?.access_token;
    if (!token) throw new Error("登录状态已失效，请重新登录");
    await apiDownload(`/resumes/${id}/export-pdf`, token, `${resume?.title ?? "LockOffer 简历"}.pdf`);
  }

  async function review(request: ResumeAiReviewRequest): Promise<ResumeAiReviewResult> {
    const token = loadAuthSession()?.access_token;
    if (!token) throw new Error("登录状态已失效，请重新登录");
    return apiRequest<ResumeAiReviewResult>(`/resumes/${id}/ai-review`, {
      method: "POST", accessToken: token, body: JSON.stringify(request),
    });
  }

  async function decide(suggestionId: string, action: "accept" | "reject", editedText?: string): Promise<ResumeRecord | null> {
    const token = loadAuthSession()?.access_token;
    if (!token) throw new Error("登录状态已失效，请重新登录");
    const result = await apiRequest<{ suggestion: unknown; resume: ResumeRecord | null }>(
      `/resumes/${id}/suggestions/${suggestionId}/decide`,
      { method: "POST", accessToken: token, body: JSON.stringify({ action, edited_text: editedText }) },
    );
    if (result.resume) {
      setResume(result.resume);
      setRevisions(await apiRequest<ResumeRevisionRecord[]>(`/resumes/${id}/revisions`, { accessToken: token }));
    }
    return result.resume;
  }

  async function matchJd(rawJdText: string): Promise<JdMatchResult> {
    const token = loadAuthSession()?.access_token;
    if (!token) throw new Error("登录状态已失效，请重新登录");
    return apiRequest<JdMatchResult>(`/resumes/${id}/jd-match`, {
      method: "POST", accessToken: token, body: JSON.stringify({ raw_jd_text: rawJdText }),
    });
  }

  async function prepareGap(gap: JdRealGapItem) {
    const token = loadAuthSession()?.access_token;
    if (!token) throw new Error("登录状态已失效，请重新登录");
    await apiRequest<{ topic_key: string; reliability: number; created: boolean }>(
      `/resumes/${id}/jd-match/prepare`,
      {
        method: "POST",
        accessToken: token,
        body: JSON.stringify({ topic_key: gap.topic_key, jd_requirement: gap.jd_requirement }),
      },
    );
  }

  async function importResume(file: File): Promise<ResumeRecord> {
    const token = loadAuthSession()?.access_token;
    if (!token) throw new Error("登录状态已失效，请重新登录");
    const form = new FormData();
    form.append("file", file);
    const imported = await apiRequest<ResumeRecord>("/resumes/import", {
      method: "POST", accessToken: token, body: form,
    });
    router.push(`/resumes/${imported.id}`);
    return imported;
  }

  if (error) return <div className="resume-route-state is-error" role="alert"><AlertCircle size={17} />{error}</div>;
  if (!resume) return <div className="resume-route-state" role="status">正在载入简历与版本记录…</div>;
  return <ResumeStudio onDecide={decide} onExport={exportPdf} onImport={importResume} onJdMatch={matchJd} onPrepareGap={prepareGap} onRestore={restore} onReview={review} onSave={save} resume={resume} revisions={revisions} />;
}
