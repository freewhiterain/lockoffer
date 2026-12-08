"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import React from "react";

import { ResumeTemplateGallery } from "@/components/resume/ResumeTemplateGallery";
import type { ResumeTemplateId } from "@/lib/resume-schema";

export default function ResumeTemplatesPage() {
  const router = useRouter();
  return <div className="workspace-page resume-templates-page"><Link className="resume-back-link" href="/resumes"><ArrowLeft size={14} />返回简历</Link><header className="resume-gallery-heading"><div><p className="workspace-eyebrow">TEMPLATE GALLERY</p><h1>找到适合你的表达方式</h1><p>六套共用同一份简历内容，更换版式时经历不会丢失。</p></div><span>01 — 06</span></header><ResumeTemplateGallery onUseTemplate={(id: ResumeTemplateId) => router.push(`/resumes/new?template=${id}`)} /></div>;
}
