"use client";

import React, { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import ResumePaper from "@/components/resumes/ResumePaper";
import type { DocumentRecord } from "@/components/resumes/templates";
import css from "@/components/resumes/paper.module.css";
import { apiRequest } from "@/lib/api";

export default function PrintResumePage() {
  const { id } = useParams<{ id: string }>();
  const [record, setRecord] = useState<DocumentRecord | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    const token = new URLSearchParams(window.location.search).get("token");
    if (!token) {
      setError(true);
      return;
    }
    const controller = new AbortController();
    setError(false);
    apiRequest<DocumentRecord>(
      `/resumes/${id}/print?token=${encodeURIComponent(token)}`,
      {
        cache: "no-store",
        signal: controller.signal,
        skipAuthRefresh: true,
      },
    )
      .then((data) => {
        if (!controller.signal.aborted) setRecord(data);
      })
      .catch(() => {
        if (!controller.signal.aborted) setError(true);
      });
    return () => controller.abort();
  }, [id]);

  if (error) return <p role="alert">请回到简历编辑页重新导出 PDF。</p>;
  if (!record || record.id !== id)
    return <p data-resume-ready="false">正在排版…</p>;
  return (
    <main className={css.print}>
      <ResumePaper
        paperId="resume-paper"
        content={record.content_json}
        styleConfig={record.style_config}
        templateId={record.template_id}
      />
    </main>
  );
}
