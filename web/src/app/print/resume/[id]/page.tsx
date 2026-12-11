"use client";

import { useParams } from "next/navigation";
import React, { useEffect, useState } from "react";
import ResumePaper from "@/components/resumes/ResumePaper";
import { apiRequest } from "@/lib/api";
import type { ResumeItem } from "@/lib/types";

export default function PrintResumePage() {
  const params = useParams<{ id: string }>();
  const [resume, setResume] = useState<ResumeItem | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    const token = new URLSearchParams(window.location.search).get("token");
    if (!token) { setError(true); return; }
    apiRequest<ResumeItem>(`/resumes/${params.id}/print?token=${encodeURIComponent(token)}`, { skipAuthRefresh: true })
      .then(setResume).catch(() => setError(true));
  }, [params.id]);
  if (!resume) return <main className="min-h-screen bg-white">{error ? <p className="p-8 text-sm text-slate-500">简历暂时无法载入</p> : <div data-resume-ready="false" className="min-h-screen"/>}</main>;
  return <main className="min-h-screen bg-white"><ResumePaper content={resume.content_json} paperId="resume-paper" styleConfig={resume.style_config} templateId={resume.template_id}/></main>;
}
