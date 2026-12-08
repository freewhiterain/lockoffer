"use client";

import { AlertCircle, Printer } from "lucide-react";
import React, { useEffect, useState } from "react";

import { ResumeTemplatePreview } from "@/components/resume/templates";
import { apiRequest } from "@/lib/api";
import type { ResumeRecord } from "@/lib/resume-schema";

export function ResumePrintPage({ resumeId, token }: { resumeId: string; token: string }) {
  const [resume, setResume] = useState<ResumeRecord | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let cancelled = false;
    if (!token) { setError("打印链接无效或已过期"); return () => { cancelled = true; }; }
    void apiRequest<ResumeRecord>(`/resumes/${encodeURIComponent(resumeId)}/print?token=${encodeURIComponent(token)}`, { cache: "no-store" })
      .then((value) => { if (!cancelled) setResume(value); })
      .catch((cause: unknown) => { if (!cancelled) setError(cause instanceof Error ? cause.message : "打印内容暂时不可用"); });
    return () => { cancelled = true; };
  }, [resumeId, token]);

  useEffect(() => {
    if (resume) document.title = `${resume.title} · LockOffer`;
  }, [resume]);

  if (error) return <main className="resume-print-error" role="alert"><AlertCircle size={18} /><span>{error}</span></main>;
  if (!resume) return <main className="resume-print-loading" role="status">正在准备打印页面…</main>;
  return <main className="resume-print-page"><button className="resume-print-action" onClick={() => window.print()} type="button"><Printer size={15} />打印 / 保存为 PDF</button><ResumeTemplatePreview content={resume.content_json} paperId="resume-paper" style={resume.style_config} templateId={resume.template_id} /></main>;
}
