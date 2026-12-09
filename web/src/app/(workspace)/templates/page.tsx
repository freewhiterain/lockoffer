"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import React from "react";

import { ResumeTemplateGallery } from "@/components/resume/ResumeTemplateGallery";
import type { ResumeTemplateId } from "@/lib/resume-schema";

export default function ResumeTemplatesPage() {
  const router = useRouter();
  return <div className="workspace-page resume-templates-page"><Link className="resume-back-link" href="/resumes"><ArrowLeft size={14} />返回简历</Link><ResumeTemplateGallery onUseTemplate={(id: ResumeTemplateId) => router.push(`/resumes/new?template=${id}`)} /></div>;
}
