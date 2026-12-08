"use client";

import { ArrowUpRight, Maximize2, X } from "lucide-react";
import React, { useMemo, useState } from "react";

import { ResumeTemplatePreview, RESUME_TEMPLATES } from "@/components/resume/templates";
import {
  RESUME_TEMPLATE_IDS,
  ResumeContentSchema,
  ResumeStyleConfigSchema,
  type ResumeTemplateId,
} from "@/lib/resume-schema";

const filters = [
  { id: "all", label: "全部" },
  { id: "technical", label: "技术研发" },
  { id: "product", label: "产品运营" },
  { id: "design", label: "设计创意" },
  { id: "finance", label: "金融法务" },
  { id: "academic", label: "学术通用" },
] as const;
type GalleryFilter = (typeof filters)[number]["id"];

const templateGroups: Record<ResumeTemplateId, GalleryFilter[]> = {
  "atelier-clean": ["technical", "product", "design", "finance", "academic"],
  "swiss-editorial": ["product", "design", "technical"],
  "pine-banner": ["product", "technical"],
  "compact-tech": ["technical"],
  "executive-split": ["product", "finance"],
  "academic-minimal": ["academic", "finance"],
};

const demoContent = ResumeContentSchema.parse({
  basics: { name: "周行", headline: "后端开发工程师 · 2027 届", phone: "138-0000-0000", email: "zhou@example.com", city: "上海" },
  education: [{ id: "edu-demo", school: "星海大学", degree: "计算机科学与技术 · 本科", start_date: "2023.09", end_date: "2027.06", gpa: "3.82 / 4.0", highlights: ["操作系统、计算机网络、数据库系统"] }],
  internships: [{ id: "intern-demo", company: "星河科技", role: "后端开发实习生", start_date: "2026.06", end_date: "2026.09", city: "上海", bullets: [{ id: "bullet-demo", text: "使用 Kafka 重构订单异步链路，峰值处理能力提升 3 倍。" }] }],
  projects: [{ id: "project-demo", name: "分布式库存系统", role: "核心开发者", start_date: "2025.11", end_date: "2026.03", tech_stack: ["Go", "Redis", "MySQL"], bullets: [{ id: "project-bullet-demo", text: "基于 Redis Lua 实现原子预扣减，避免并发超卖。" }] }],
  skills: [{ id: "skill-demo", category: "技术栈", items: "Go · Python · Redis · Kafka" }],
  awards: [{ id: "award-demo", title: "ACM 区域赛银奖", date: "2025.11", detail: "" }],
});
const demoStyle = ResumeStyleConfigSchema.parse({});

export function ResumeTemplateGallery({ onUseTemplate }: { onUseTemplate: (id: ResumeTemplateId) => void }) {
  const [filter, setFilter] = useState<GalleryFilter>("all");
  const [largePreview, setLargePreview] = useState<ResumeTemplateId | null>(null);
  const visibleTemplates = useMemo(
    () => RESUME_TEMPLATE_IDS.filter((id) => filter === "all" || templateGroups[id].includes(filter)),
    [filter],
  );
  const selected = largePreview ? RESUME_TEMPLATES[largePreview] : null;

  return (
    <div className="resume-gallery">
      <div aria-label="岗位方向筛选" className="resume-gallery-filters" role="group">
        {filters.map((item) => <button aria-pressed={filter === item.id} className={filter === item.id ? "is-active" : ""} key={item.id} onClick={() => setFilter(item.id)} type="button">{item.label}</button>)}
      </div>
      <div className="resume-template-card-grid">
        {visibleTemplates.map((id) => {
          const info = RESUME_TEMPLATES[id];
          return (
            <article className="resume-template-card" key={id}>
              <div aria-label={`${info.name} 模板预览`} className="resume-template-thumb">
                <div className="resume-template-thumb-scale"><ResumeTemplatePreview content={demoContent} paperId={`template-${id}`} style={demoStyle} templateId={id} /></div>
              </div>
              <div className="resume-template-card-copy"><div><p className="workspace-eyebrow">{info.direction}</p><h2>{info.name}</h2></div><button aria-label={`预览 ${info.name}`} className="resume-template-preview-button" onClick={() => setLargePreview(id)} type="button"><Maximize2 size={14} /></button></div>
              <p className="resume-template-description">{info.description}</p>
              <button className="button button-primary resume-template-use-button" onClick={() => onUseTemplate(id)} type="button">用此模板创建<ArrowUpRight size={14} /></button>
            </article>
          );
        })}
      </div>
      {selected && largePreview && (
        <div className="resume-gallery-modal-backdrop" onClick={() => setLargePreview(null)}>
          <section aria-label={`${selected.name} 模板大图预览`} aria-modal="true" className="resume-gallery-modal" onClick={(event) => event.stopPropagation()} role="dialog">
            <header><div><p className="workspace-eyebrow">TEMPLATE PREVIEW</p><h2>{selected.name}</h2></div><button aria-label="关闭模板预览" onClick={() => setLargePreview(null)} type="button"><X size={17} /></button></header>
            <div className="resume-gallery-modal-paper"><ResumeTemplatePreview content={demoContent} paperId={`modal-${largePreview}`} style={demoStyle} templateId={largePreview} /></div>
            <button className="button button-primary" onClick={() => onUseTemplate(largePreview)} type="button">用此模板创建<ArrowUpRight size={14} /></button>
          </section>
        </div>
      )}
    </div>
  );
}
