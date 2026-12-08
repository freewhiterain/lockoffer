"use client";

import React, { type ComponentType, type ReactNode } from "react";

import {
  RESUME_SECTION_IDS,
  type ResumeContent,
  type ResumeSectionId,
  type ResumeStyleConfig,
  type ResumeTemplateId,
} from "@/lib/resume-schema";

export interface ResumeTemplateProps {
  content: ResumeContent;
  style: ResumeStyleConfig;
  paperId?: string;
  highlights?: Readonly<Record<string, "added" | "removed" | "changed">>;
  onSelectBullet?: (path: string, text: string) => void;
}

export interface ResumeTemplateDefinition {
  id: ResumeTemplateId;
  name: string;
  direction: string;
  description: string;
  component: ComponentType<ResumeTemplateProps>;
}

const sectionLabels: Record<ResumeSectionId, string> = {
  education: "教育经历",
  internships: "实习经历",
  projects: "项目经历",
  skills: "专业技能",
  awards: "荣誉奖项",
};

function BulletList({
  bullets,
  basePath,
  onSelectBullet,
  highlights,
}: {
  bullets: ResumeContent["internships"][number]["bullets"];
  basePath: string;
  onSelectBullet?: ResumeTemplateProps["onSelectBullet"];
  highlights?: ResumeTemplateProps["highlights"];
}) {
  if (!bullets.length) return null;
  return (
    <ul className="resume-bullets">
      {bullets.map((bullet, index) => {
        const path = `${basePath}/bullets/${index}/text`;
        const content = <>{bullet.text || <span className="resume-placeholder">补充一条成果与影响</span>}</>;
        return (
          <li key={bullet.id}>
            <p
              className={highlights?.[path] ? `resume-diff-${highlights[path]}` : undefined}
              data-resume-path={path}
              onClick={onSelectBullet ? () => onSelectBullet(path, bullet.text) : undefined}
              onKeyDown={onSelectBullet ? (event) => {
                if (event.key === "Enter" || event.key === " ") onSelectBullet(path, bullet.text);
              } : undefined}
              role={onSelectBullet ? "button" : undefined}
              tabIndex={onSelectBullet ? 0 : undefined}
            >
              {content}
            </p>
          </li>
        );
      })}
    </ul>
  );
}

function EntryHeading({ title, subtitle, date, location }: {
  title: string;
  subtitle?: string;
  date?: string;
  location?: string;
}) {
  return (
    <div className="resume-entry-heading">
      <div><strong>{title || <span className="resume-placeholder">填写名称</span>}</strong>{subtitle && <span>{subtitle}</span>}</div>
      <div className="resume-entry-meta"><span>{date}</span>{location && <span>{location}</span>}</div>
    </div>
  );
}

function RenderSection({
  section,
  content,
  onSelectBullet,
  highlights,
}: {
  section: ResumeSectionId;
  content: ResumeContent;
  onSelectBullet?: ResumeTemplateProps["onSelectBullet"];
  highlights?: ResumeTemplateProps["highlights"];
}) {
  let body: ReactNode;
  if (section === "education") {
    body = content.education.map((entry, index) => (
      <div className="resume-entry" key={entry.id}>
        <EntryHeading title={entry.school} subtitle={entry.degree} date={[entry.start_date, entry.end_date].filter(Boolean).join(" — ")} />
        {entry.gpa && <p className="resume-entry-detail">GPA：{entry.gpa}</p>}
        {entry.highlights.length > 0 && <p className="resume-entry-detail">{entry.highlights.join(" · ")}</p>}
        <span className="resume-visually-hidden">教育经历 {index + 1}</span>
      </div>
    ));
  } else if (section === "internships") {
    body = content.internships.map((entry, index) => (
      <div className="resume-entry" key={entry.id}>
        <EntryHeading title={entry.company} subtitle={entry.role} date={[entry.start_date, entry.end_date].filter(Boolean).join(" — ")} location={entry.city} />
        <BulletList bullets={entry.bullets} basePath={`/internships/${index}`} onSelectBullet={onSelectBullet} highlights={highlights} />
      </div>
    ));
  } else if (section === "projects") {
    body = content.projects.map((entry, index) => (
      <div className="resume-entry" key={entry.id}>
        <EntryHeading title={entry.name} subtitle={entry.role} date={[entry.start_date, entry.end_date].filter(Boolean).join(" — ")} />
        {entry.tech_stack.length > 0 && <div className="resume-tech-tags">{entry.tech_stack.map((tag) => <span key={tag}>{tag}</span>)}</div>}
        <BulletList bullets={entry.bullets} basePath={`/projects/${index}`} onSelectBullet={onSelectBullet} highlights={highlights} />
      </div>
    ));
  } else if (section === "skills") {
    body = content.skills.map((entry) => <p className="resume-skill-line" key={entry.id}><strong>{entry.category}</strong><span>{entry.items}</span></p>);
  } else {
    body = content.awards.map((entry) => <div className="resume-entry resume-award" key={entry.id}><EntryHeading title={entry.title} date={entry.date} /><p className="resume-entry-detail">{entry.detail}</p></div>);
  }

  return (
    <section className={`resume-section resume-section-${section}`} data-resume-section={section}>
      <h2>{sectionLabels[section]}</h2>
      <div className="resume-section-body">
        {body && (Array.isArray(body) ? body.length > 0 : true) ? body : <p className="resume-placeholder">添加{sectionLabels[section]}</p>}
      </div>
    </section>
  );
}

function ResumeHeader({ content, variant }: { content: ResumeContent; variant: string }) {
  const { basics } = content;
  const contacts = [basics.phone, basics.email, basics.city].filter(Boolean);
  return (
    <header className={`resume-header resume-header-${variant}`}>
      <div className="resume-name-block">
        {basics.avatar_url && <img alt="" className="resume-avatar" src={basics.avatar_url} />}
        <div><h1>{basics.name || <span className="resume-placeholder">你的姓名</span>}</h1>{basics.headline && <p>{basics.headline}</p>}</div>
      </div>
      <div className="resume-contact-row">
        {contacts.map((contact) => <span key={contact}>{contact}</span>)}
        {basics.links.map((link) => link.url ? <a href={link.url} key={`${link.label}-${link.url}`} rel="noreferrer" target="_blank">{link.label || link.url}</a> : null)}
      </div>
    </header>
  );
}

function ResumePaper({
  content,
  style,
  paperId,
  templateId,
  sections,
  onSelectBullet,
  highlights,
}: ResumeTemplateProps & { templateId: ResumeTemplateId; sections: ResumeSectionId[] }) {
  return (
    <article
      className={`resume-document template-${templateId}`}
      data-resume-ready="true"
      id={paperId ?? "resume-paper"}
      style={{
        "--resume-accent": style.accent_color,
        "--resume-font-size": `${style.font_size_pt}pt`,
        "--resume-line-height": style.line_height,
        "--resume-margin": `${style.page_margin_mm}mm`,
        fontFamily: style.font_family === "noto-serif" ? "'Noto Serif SC', 'Songti SC', serif" : "'Noto Sans SC', 'Microsoft YaHei', sans-serif",
      } as React.CSSProperties}
    >
      <ResumeHeader content={content} variant={templateId} />
      <div className="resume-template-grid">
        {sections.map((section) => <RenderSection content={content} highlights={highlights} key={section} onSelectBullet={onSelectBullet} section={section} />)}
      </div>
    </article>
  );
}

function AtelierClean(props: ResumeTemplateProps) {
  return <ResumePaper {...props} sections={[...props.content.section_order]} templateId="atelier-clean" />;
}

function SwissEditorial(props: ResumeTemplateProps) {
  return <ResumePaper {...props} sections={[...props.content.section_order]} templateId="swiss-editorial" />;
}

function PineBanner(props: ResumeTemplateProps) {
  return <ResumePaper {...props} sections={[...props.content.section_order]} templateId="pine-banner" />;
}

function CompactTech(props: ResumeTemplateProps) {
  return <ResumePaper {...props} sections={[...props.content.section_order]} templateId="compact-tech" />;
}

function ExecutiveSplit(props: ResumeTemplateProps) {
  const sidebar = props.content.section_order.filter((section) => section === "education" || section === "skills");
  const main = props.content.section_order.filter((section) => section !== "education" && section !== "skills");
  return (
    <article
      className="resume-document template-executive-split"
      data-resume-ready="true"
      id={props.paperId ?? "resume-paper"}
      style={{
        "--resume-accent": props.style.accent_color,
        "--resume-font-size": `${props.style.font_size_pt}pt`,
        "--resume-line-height": props.style.line_height,
        "--resume-margin": `${props.style.page_margin_mm}mm`,
        fontFamily: props.style.font_family === "noto-serif" ? "'Noto Serif SC', 'Songti SC', serif" : "'Noto Sans SC', 'Microsoft YaHei', sans-serif",
      } as React.CSSProperties}
    >
      <div className="resume-executive-layout">
        <aside><ResumeHeader content={props.content} variant="executive-split" />{sidebar.map((section) => <RenderSection content={props.content} highlights={props.highlights} key={section} onSelectBullet={props.onSelectBullet} section={section} />)}</aside>
        <div className="resume-executive-main">{main.map((section) => <RenderSection content={props.content} highlights={props.highlights} key={section} onSelectBullet={props.onSelectBullet} section={section} />)}</div>
      </div>
    </article>
  );
}

function AcademicMinimal(props: ResumeTemplateProps) {
  return <ResumePaper {...props} sections={[...props.content.section_order]} templateId="academic-minimal" />;
}

export const RESUME_TEMPLATE_IDS = [
  "atelier-clean", "swiss-editorial", "pine-banner", "compact-tech", "executive-split", "academic-minimal",
] as const satisfies readonly ResumeTemplateId[];

export const RESUME_TEMPLATES: Record<ResumeTemplateId, ResumeTemplateDefinition> = {
  "atelier-clean": { id: "atelier-clean", name: "Atelier Clean", direction: "技术研发 · 产品运营", description: "清晰克制的单栏结构，适合多数校招与社招岗位。", component: AtelierClean },
  "swiss-editorial": { id: "swiss-editorial", name: "Swiss Editorial", direction: "产品运营 · 设计创意", description: "左侧日期轴与右侧经历并行，像一本精简作品集。", component: SwissEditorial },
  "pine-banner": { id: "pine-banner", name: "Pine Banner", direction: "运营市场 · 管理岗位", description: "墨松绿姓名顶栏，建立明确的第一视觉层级。", component: PineBanner },
  "compact-tech": { id: "compact-tech", name: "Compact Tech", direction: "技术研发", description: "紧凑单栏配合技术标签，让项目细节更突出。", component: CompactTech },
  "executive-split": { id: "executive-split", name: "Executive Split", direction: "资深岗位 · 产品运营", description: "左侧信息与技能、右侧经历，适合履历较长的候选人。", component: ExecutiveSplit },
  "academic-minimal": { id: "academic-minimal", name: "Academic Minimal", direction: "学术通用 · 金融法务", description: "黑白衬线与规整标题，适合学术及传统行业。", component: AcademicMinimal },
};

export function ResumeTemplatePreview(props: ResumeTemplateProps & { templateId: ResumeTemplateId }) {
  const Template = RESUME_TEMPLATES[props.templateId].component;
  return <Template {...props} />;
}

export { RESUME_SECTION_IDS };
