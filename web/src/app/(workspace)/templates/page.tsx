"use client";

import Link from "next/link";
import { ArrowRight, Eye, Layers3 } from "lucide-react";
import React, { useState } from "react";
import ResumePaper from "@/components/resumes/ResumePaper";
import { RESUME_TEMPLATES, SAMPLE_RESUME_CONTENT, type ResumeTemplateId } from "@/components/resumes/templates";
import Modal from "@/components/ui/Modal";
import { Button } from "@/components/ui/Primitives";

const FILTERS = ["全部", "技术研发", "产品运营", "设计创意", "金融法务", "学术通用"];
export default function TemplatesPage() {
  const [filter, setFilter] = useState("全部");
  const [preview, setPreview] = useState<ResumeTemplateId | null>(null);
  const shown = RESUME_TEMPLATES.filter((template) => filter === "全部" || template.roles.includes(filter as never));
  const selected = RESUME_TEMPLATES.find((template) => template.id === preview);
  return <main className="mx-auto flex h-full max-w-[1440px] flex-col gap-6 overflow-y-auto px-5 py-7 xl:px-8"><header className="flex flex-wrap items-end justify-between gap-4"><div><p className="text-sm font-medium text-[#0f766e]">为经历找到合适表达</p><h1 className="mt-1 text-2xl font-semibold tracking-tight">简历模板</h1><p className="mt-1 text-sm text-slate-500">六种清晰克制的版式，内容都可以继续编辑。</p></div><Link className="text-sm font-medium text-slate-600 hover:text-[#0f5b52]" href="/resumes">返回我的简历 <ArrowRight className="ml-1 inline" size={15}/></Link></header>
    <nav aria-label="岗位类别筛选" className="flex flex-wrap gap-2">{FILTERS.map((item) => <button key={item} onClick={() => setFilter(item)} className={`rounded-full px-3.5 py-2 text-sm transition ${filter === item ? "bg-[#0f3d3e] text-white" : "border border-slate-200 bg-white text-slate-600 hover:border-emerald-200 hover:text-[#0f5b52]"}`}>{item}</button>)}</nav>
    <section className="grid gap-5 md:grid-cols-2 xl:grid-cols-3">{shown.map((template) => <article key={template.id} className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm"><div className="relative mx-auto aspect-[794/350] overflow-hidden bg-slate-100"><div className="absolute left-1/2 top-0 origin-top" style={{ transform: "translateX(-50%) scale(0.31)" }}><ResumePaper content={SAMPLE_RESUME_CONTENT} paperId={`preview-${template.id}`} templateId={template.id}/></div><button onClick={() => setPreview(template.id)} className="absolute right-3 top-3 flex h-9 w-9 items-center justify-center rounded-full border border-white/80 bg-white/90 text-slate-700 shadow-sm hover:bg-white" aria-label={`预览${template.name}`}><Eye size={16}/></button></div><div className="p-5"><div className="flex items-center justify-between"><h2 className="font-semibold text-slate-900">{template.name}</h2><span className="rounded-full bg-emerald-50 px-2.5 py-1 text-xs text-emerald-800">{template.category}</span></div><p className="mt-2 min-h-10 text-sm leading-6 text-slate-500">{template.description}</p><div className="mt-4 flex items-center justify-between gap-3"><button onClick={() => setPreview(template.id)} className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 hover:text-slate-900"><Eye size={15}/>展开预览</button><Link href={`/resumes/new?template=${template.id}`}><Button variant="brand" size="sm">用此模板创建<ArrowRight size={14}/></Button></Link></div></div></article>)}</section>
    <Modal open={Boolean(selected)} onClose={() => setPreview(null)} title={selected?.name ?? "模板预览"} subtitle={selected?.description} maxWidthClass="max-w-5xl" footer={selected && <Link href={`/resumes/new?template=${selected.id}`}><Button variant="brand">用此模板创建<ArrowRight size={15}/></Button></Link>}><div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_240px]"><div className="flex max-h-[62vh] justify-center overflow-hidden rounded-xl bg-slate-100 p-4"><div className="origin-top" style={{ transform: "scale(0.62)" }}><ResumePaper content={SAMPLE_RESUME_CONTENT} paperId="template-modal-paper" templateId={selected?.id}/></div></div><aside className="rounded-xl bg-[#f5f8f6] p-4"><div className="flex items-center gap-2 text-sm font-semibold text-[#0f3d3e]"><Layers3 size={16}/>适合方向</div><div className="mt-3 flex flex-wrap gap-2">{selected?.roles.map((role) => <span key={role} className="rounded-full bg-white px-2.5 py-1.5 text-xs text-slate-600">{role}</span>)}</div><p className="mt-4 text-sm leading-6 text-slate-600">{selected?.description}</p></aside></div></Modal>
  </main>;
}
