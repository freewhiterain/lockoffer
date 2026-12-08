"use client";

import { ArrowLeft, ArrowRight, Check, FileText } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import React, { useState } from "react";

import { RESUME_TEMPLATES } from "@/components/resume/templates";
import { apiRequest } from "@/lib/api";
import { loadAuthSession } from "@/lib/auth";
import { RESUME_TEMPLATE_IDS, type ResumeRecord, type ResumeTemplateId } from "@/lib/resume-schema";

export function ResumeCreateClient({ initialTemplate }: { initialTemplate: ResumeTemplateId }) {
  const router = useRouter();
  const [title, setTitle] = useState("我的简历");
  const [templateId, setTemplateId] = useState<ResumeTemplateId>(initialTemplate);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function create() {
    const token = loadAuthSession()?.access_token;
    if (!token) { router.replace("/login"); return; }
    setBusy(true); setError("");
    try {
      const resume = await apiRequest<ResumeRecord>("/resumes", {
        method: "POST",
        accessToken: token,
        body: JSON.stringify({ title: title.trim() || "我的简历", template_id: templateId }),
      });
      router.replace(`/resumes/${resume.id}`);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "创建简历失败"); setBusy(false); }
  }

  return (
    <div className="workspace-page resume-create-page">
      <Link className="resume-back-link" href="/resumes"><ArrowLeft size={14} />返回简历</Link>
      <header><p className="workspace-eyebrow">CREATE A RESUME</p><h1>开始一份新简历</h1><p>先为这份简历命名并选择版式，之后可以随时更换模板。</p></header>
      <section aria-labelledby="resume-create-title" className="resume-create-card">
        <label className="resume-field" htmlFor="new-resume-title"><span>简历名称</span><input id="new-resume-title" maxLength={120} onChange={(event) => setTitle(event.target.value)} value={title} /></label>
        <fieldset><legend>选择模板</legend><div className="resume-create-template-grid">{RESUME_TEMPLATE_IDS.map((id) => { const item = RESUME_TEMPLATES[id]; return <button aria-pressed={templateId === id} className={templateId === id ? "resume-create-template is-selected" : "resume-create-template"} key={id} onClick={() => setTemplateId(id)} type="button"><span className="resume-create-template-icon">{templateId === id ? <Check size={16} /> : <FileText size={16} />}</span><strong>{item.name}</strong><small>{item.direction}</small><span>{item.description}</span></button>; })}</div></fieldset>
        {error && <p className="resume-create-error" role="alert">{error}</p>}
        <div className="resume-create-actions"><span>内容会从空白简历开始，你可以在编辑器中补充经历。</span><button className="button button-primary" disabled={busy} onClick={() => void create()} type="button">{busy ? "正在创建…" : "创建并开始编辑"}<ArrowRight size={15} /></button></div>
      </section>
    </div>
  );
}
