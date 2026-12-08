"use client";

import {
  DndContext,
  KeyboardSensor,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core";
import {
  SortableContext,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { ArrowDown, ArrowUp, GripVertical, Plus, Trash2 } from "lucide-react";
import React from "react";

import {
  reorderResumeSections,
  type AwardEntry,
  type EducationEntry,
  type InternshipEntry,
  type ProjectEntry,
  type ResumeContent,
  type ResumeSectionId,
  type SkillEntry,
} from "@/lib/resume-schema";

const sectionLabels: Record<ResumeSectionId, string> = {
  education: "教育经历",
  internships: "实习经历",
  projects: "项目经历",
  skills: "专业技能",
  awards: "荣誉奖项",
};

interface ResumeContentEditorProps {
  content: ResumeContent;
  onChange: (content: ResumeContent) => void;
}

function createId(prefix: string): string {
  return `${prefix}_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`;
}

function Field({
  id,
  label,
  value,
  onChange,
  multiline = false,
  placeholder,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  multiline?: boolean;
  placeholder?: string;
}) {
  return (
    <label className="resume-field" htmlFor={id}>
      <span>{label}</span>
      {multiline ? (
        <textarea id={id} onChange={(event) => onChange(event.target.value)} placeholder={placeholder} rows={3} value={value} />
      ) : (
        <input id={id} onChange={(event) => onChange(event.target.value)} placeholder={placeholder} value={value} />
      )}
    </label>
  );
}

function SortableSection({
  section,
  index,
  count,
  onMove,
}: {
  section: ResumeSectionId;
  index: number;
  count: number;
  onMove: (section: ResumeSectionId, direction: -1 | 1) => void;
}) {
  const { attributes, isDragging, listeners, setNodeRef, transform, transition } = useSortable({ id: section });
  return (
    <li
      className={isDragging ? "resume-sort-row is-dragging" : "resume-sort-row"}
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
    >
      <button aria-label={`拖动${sectionLabels[section]}`} className="resume-sort-handle" type="button" {...attributes} {...listeners}>
        <GripVertical size={14} />
      </button>
      <span>{sectionLabels[section]}</span>
      <button aria-label={`将${sectionLabels[section]}上移`} disabled={index === 0} onClick={() => onMove(section, -1)} type="button"><ArrowUp size={13} /></button>
      <button aria-label={`将${sectionLabels[section]}下移`} disabled={index === count - 1} onClick={() => onMove(section, 1)} type="button"><ArrowDown size={13} /></button>
    </li>
  );
}

function EntryCard({ title, onRemove, children }: { title: string; onRemove: () => void; children: React.ReactNode }) {
  return (
    <div className="resume-edit-entry">
      <div className="resume-edit-entry-heading"><strong>{title}</strong><button aria-label={`删除${title}`} onClick={onRemove} type="button"><Trash2 size={13} /></button></div>
      {children}
    </div>
  );
}

function BulletFields({
  bullets,
  onChange,
}: {
  bullets: Array<{ id: string; text: string }>;
  onChange: (bullets: Array<{ id: string; text: string }>) => void;
}) {
  return (
    <div className="resume-bullet-editor">
      {bullets.map((bullet, index) => (
        <div className="resume-bullet-edit-row" key={bullet.id}>
          <Field
            id={`bullet-${bullet.id}`}
            label={`成果描述 ${index + 1}`}
            multiline
            onChange={(text) => onChange(bullets.map((item) => item.id === bullet.id ? { ...item, text } : item))}
            value={bullet.text}
          />
          <button aria-label={`删除成果描述 ${index + 1}`} onClick={() => onChange(bullets.filter((item) => item.id !== bullet.id))} type="button"><Trash2 size={12} /></button>
        </div>
      ))}
      <button className="resume-add-inline" onClick={() => onChange([...bullets, { id: createId("bullet"), text: "" }])} type="button"><Plus size={13} />添加成果描述</button>
    </div>
  );
}

function EducationEditor({ content, onChange }: ResumeContentEditorProps) {
  const update = (id: string, patch: Partial<EducationEntry>) => onChange({
    ...content,
    education: content.education.map((entry) => entry.id === id ? { ...entry, ...patch } : entry),
  });
  return (
    <div className="resume-entry-editor-list">
      {content.education.map((entry, index) => (
        <EntryCard key={entry.id} onRemove={() => onChange({ ...content, education: content.education.filter((item) => item.id !== entry.id) })} title={`教育经历 ${index + 1}`}>
          <div className="resume-field-grid"><Field id={`edu-school-${entry.id}`} label="学校" onChange={(school) => update(entry.id, { school })} value={entry.school} /><Field id={`edu-degree-${entry.id}`} label="学历与专业" onChange={(degree) => update(entry.id, { degree })} value={entry.degree} /></div>
          <div className="resume-field-grid"><Field id={`edu-start-${entry.id}`} label="开始时间" onChange={(start_date) => update(entry.id, { start_date })} value={entry.start_date} /><Field id={`edu-end-${entry.id}`} label="结束时间" onChange={(end_date) => update(entry.id, { end_date })} value={entry.end_date} /></div>
          <Field id={`edu-gpa-${entry.id}`} label="GPA / 排名" onChange={(gpa) => update(entry.id, { gpa })} value={entry.gpa} />
          <Field id={`edu-highlights-${entry.id}`} label="课程与亮点（每行一项）" multiline onChange={(text) => update(entry.id, { highlights: text.split(/\r?\n/).slice(0, 12) })} value={entry.highlights.join("\n")} />
        </EntryCard>
      ))}
      <button className="resume-add-button" onClick={() => onChange({ ...content, education: [...content.education, { id: createId("edu"), school: "", degree: "", start_date: "", end_date: "", gpa: "", highlights: [] }] })} type="button"><Plus size={14} />添加教育经历</button>
    </div>
  );
}

function InternshipEditor({ content, onChange }: ResumeContentEditorProps) {
  const update = (id: string, patch: Partial<InternshipEntry>) => onChange({
    ...content,
    internships: content.internships.map((entry) => entry.id === id ? { ...entry, ...patch } : entry),
  });
  return (
    <div className="resume-entry-editor-list">
      {content.internships.map((entry, index) => (
        <EntryCard key={entry.id} onRemove={() => onChange({ ...content, internships: content.internships.filter((item) => item.id !== entry.id) })} title={`实习经历 ${index + 1}`}>
          <div className="resume-field-grid"><Field id={`intern-company-${entry.id}`} label="公司" onChange={(company) => update(entry.id, { company })} value={entry.company} /><Field id={`intern-role-${entry.id}`} label="岗位" onChange={(role) => update(entry.id, { role })} value={entry.role} /></div>
          <div className="resume-field-grid"><Field id={`intern-start-${entry.id}`} label="开始时间" onChange={(start_date) => update(entry.id, { start_date })} value={entry.start_date} /><Field id={`intern-end-${entry.id}`} label="结束时间" onChange={(end_date) => update(entry.id, { end_date })} value={entry.end_date} /></div>
          <Field id={`intern-city-${entry.id}`} label="城市" onChange={(city) => update(entry.id, { city })} value={entry.city} />
          <BulletFields bullets={entry.bullets} onChange={(bullets) => update(entry.id, { bullets })} />
        </EntryCard>
      ))}
      <button className="resume-add-button" onClick={() => onChange({ ...content, internships: [...content.internships, { id: createId("intern"), company: "", role: "", start_date: "", end_date: "", city: "", bullets: [] }] })} type="button"><Plus size={14} />添加实习经历</button>
    </div>
  );
}

function ProjectEditor({ content, onChange }: ResumeContentEditorProps) {
  const update = (id: string, patch: Partial<ProjectEntry>) => onChange({
    ...content,
    projects: content.projects.map((entry) => entry.id === id ? { ...entry, ...patch } : entry),
  });
  return (
    <div className="resume-entry-editor-list">
      {content.projects.map((entry, index) => (
        <EntryCard key={entry.id} onRemove={() => onChange({ ...content, projects: content.projects.filter((item) => item.id !== entry.id) })} title={`项目经历 ${index + 1}`}>
          <div className="resume-field-grid"><Field id={`project-name-${entry.id}`} label="项目名称" onChange={(name) => update(entry.id, { name })} value={entry.name} /><Field id={`project-role-${entry.id}`} label="职责" onChange={(role) => update(entry.id, { role })} value={entry.role} /></div>
          <div className="resume-field-grid"><Field id={`project-start-${entry.id}`} label="开始时间" onChange={(start_date) => update(entry.id, { start_date })} value={entry.start_date} /><Field id={`project-end-${entry.id}`} label="结束时间" onChange={(end_date) => update(entry.id, { end_date })} value={entry.end_date} /></div>
          <Field id={`project-tech-${entry.id}`} label="技术栈（逗号分隔）" onChange={(value) => update(entry.id, { tech_stack: value.split(/[，,]/).map((tag) => tag.trim()).filter(Boolean).slice(0, 30) })} value={entry.tech_stack.join("，")} />
          <BulletFields bullets={entry.bullets} onChange={(bullets) => update(entry.id, { bullets })} />
        </EntryCard>
      ))}
      <button className="resume-add-button" onClick={() => onChange({ ...content, projects: [...content.projects, { id: createId("project"), name: "", role: "", start_date: "", end_date: "", tech_stack: [], bullets: [] }] })} type="button"><Plus size={14} />添加项目经历</button>
    </div>
  );
}

function SkillsEditor({ content, onChange }: ResumeContentEditorProps) {
  const update = (id: string, patch: Partial<SkillEntry>) => onChange({ ...content, skills: content.skills.map((item) => item.id === id ? { ...item, ...patch } : item) });
  return (
    <div className="resume-entry-editor-list">
      {content.skills.map((entry, index) => <EntryCard key={entry.id} onRemove={() => onChange({ ...content, skills: content.skills.filter((item) => item.id !== entry.id) })} title={`技能组 ${index + 1}`}><Field id={`skill-category-${entry.id}`} label="类别" onChange={(category) => update(entry.id, { category })} value={entry.category} /><Field id={`skill-items-${entry.id}`} label="技能" multiline onChange={(items) => update(entry.id, { items })} value={entry.items} /></EntryCard>)}
      <button className="resume-add-button" onClick={() => onChange({ ...content, skills: [...content.skills, { id: createId("skill"), category: "", items: "" }] })} type="button"><Plus size={14} />添加技能组</button>
    </div>
  );
}

function AwardsEditor({ content, onChange }: ResumeContentEditorProps) {
  const update = (id: string, patch: Partial<AwardEntry>) => onChange({ ...content, awards: content.awards.map((item) => item.id === id ? { ...item, ...patch } : item) });
  return (
    <div className="resume-entry-editor-list">
      {content.awards.map((entry, index) => <EntryCard key={entry.id} onRemove={() => onChange({ ...content, awards: content.awards.filter((item) => item.id !== entry.id) })} title={`奖项 ${index + 1}`}><div className="resume-field-grid"><Field id={`award-title-${entry.id}`} label="奖项名称" onChange={(title) => update(entry.id, { title })} value={entry.title} /><Field id={`award-date-${entry.id}`} label="获奖时间" onChange={(date) => update(entry.id, { date })} value={entry.date} /></div><Field id={`award-detail-${entry.id}`} label="说明" onChange={(detail) => update(entry.id, { detail })} value={entry.detail} /></EntryCard>)}
      <button className="resume-add-button" onClick={() => onChange({ ...content, awards: [...content.awards, { id: createId("award"), title: "", date: "", detail: "" }] })} type="button"><Plus size={14} />添加奖项</button>
    </div>
  );
}

function SectionEditor({ section, content, onChange }: ResumeContentEditorProps & { section: ResumeSectionId }) {
  if (section === "education") return <EducationEditor content={content} onChange={onChange} />;
  if (section === "internships") return <InternshipEditor content={content} onChange={onChange} />;
  if (section === "projects") return <ProjectEditor content={content} onChange={onChange} />;
  if (section === "skills") return <SkillsEditor content={content} onChange={onChange} />;
  return <AwardsEditor content={content} onChange={onChange} />;
}

export function ResumeContentEditor({ content, onChange }: ResumeContentEditorProps) {
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const moveSection = (section: ResumeSectionId, direction: -1 | 1) => {
    const index = content.section_order.indexOf(section);
    const target = content.section_order[index + direction];
    if (target) onChange({ ...content, section_order: reorderResumeSections(content.section_order, section, target) });
  };
  const onDragEnd = (event: DragEndEvent) => {
    if (!event.over) return;
    onChange({
      ...content,
      section_order: reorderResumeSections(
        content.section_order,
        event.active.id as ResumeSectionId,
        event.over.id as ResumeSectionId,
      ),
    });
  };
  const basics = content.basics;
  const updateBasics = (key: keyof typeof basics, value: string) => onChange({ ...content, basics: { ...basics, [key]: value } });

  return (
    <div className="resume-content-editor">
      <section className="resume-edit-section basics-edit-section">
        <div className="resume-edit-section-heading"><div><p className="workspace-eyebrow">PROFILE</p><h3>基本信息</h3></div></div>
        <div className="resume-field-grid"><Field id="resume-name" label="姓名" onChange={(value) => updateBasics("name", value)} value={basics.name} /><Field id="resume-headline" label="求职方向" onChange={(value) => updateBasics("headline", value)} value={basics.headline} /></div>
        <div className="resume-field-grid"><Field id="resume-phone" label="电话" onChange={(value) => updateBasics("phone", value)} value={basics.phone} /><Field id="resume-email" label="邮箱" onChange={(value) => updateBasics("email", value)} value={basics.email} /></div>
        <Field id="resume-city" label="所在城市" onChange={(value) => updateBasics("city", value)} value={basics.city} />
      </section>

      <section aria-label="简历模块顺序" className="resume-edit-section resume-sort-section">
        <div className="resume-edit-section-heading"><div><p className="workspace-eyebrow">DOCUMENT STRUCTURE</p><h3>简历结构</h3></div><span>拖动调整顺序</span></div>
        <DndContext collisionDetection={closestCenter} onDragEnd={onDragEnd} sensors={sensors}>
          <SortableContext items={content.section_order} strategy={verticalListSortingStrategy}>
            <ol className="resume-sort-list">
              {content.section_order.map((section, index) => <SortableSection count={content.section_order.length} index={index} key={section} onMove={moveSection} section={section} />)}
            </ol>
          </SortableContext>
        </DndContext>
      </section>

      <div className="resume-edit-sections">
        {content.section_order.map((section) => (
          <section className="resume-edit-section resume-section-form" key={section}>
            <div className="resume-edit-section-heading"><div><p className="workspace-eyebrow">{section.toUpperCase()}</p><h3>{sectionLabels[section]}</h3></div></div>
            <SectionEditor content={content} onChange={onChange} section={section} />
          </section>
        ))}
      </div>
    </div>
  );
}
