import { z } from "zod";

export const RESUME_SECTION_IDS = ["education", "internships", "projects", "skills", "awards"] as const;
export const RESUME_TEMPLATE_IDS = [
  "atelier-clean",
  "swiss-editorial",
  "pine-banner",
  "compact-tech",
  "executive-split",
  "academic-minimal",
] as const;

export const ResumeTemplateIdSchema = z.enum(RESUME_TEMPLATE_IDS);
export const ResumeSectionIdSchema = z.enum(RESUME_SECTION_IDS);

const linkUrl = z.string().max(2048).refine((value) => {
  if (!value) return true;
  try {
    return ["http:", "https:"].includes(new URL(value).protocol);
  } catch {
    return false;
  }
}, "链接必须使用 http 或 https");

const ResumeLinkSchema = z.object({
  label: z.string().max(240).default(""),
  url: linkUrl.default(""),
}).strict();

const ResumeBasicsSchema = z.object({
  name: z.string().max(80).default(""),
  headline: z.string().max(160).default(""),
  phone: z.string().max(40).default(""),
  email: z.string().max(254).default(""),
  city: z.string().max(80).default(""),
  links: z.array(ResumeLinkSchema).max(8).default([]),
  avatar_url: z.string().max(2048).nullable().default(null),
}).strict();

const ResumeBulletSchema = z.object({
  id: z.string().min(1).max(64),
  text: z.string().max(1600).default(""),
}).strict();

const EducationEntrySchema = z.object({
  id: z.string().min(1).max(64),
  school: z.string().max(240).default(""),
  degree: z.string().max(240).default(""),
  start_date: z.string().max(32).default(""),
  end_date: z.string().max(32).default(""),
  gpa: z.string().max(240).default(""),
  highlights: z.array(z.string().max(240)).max(12).default([]),
}).strict();

const InternshipEntrySchema = z.object({
  id: z.string().min(1).max(64),
  company: z.string().max(240).default(""),
  role: z.string().max(240).default(""),
  start_date: z.string().max(32).default(""),
  end_date: z.string().max(32).default(""),
  city: z.string().max(240).default(""),
  bullets: z.array(ResumeBulletSchema).max(20).default([]),
}).strict();

const ProjectEntrySchema = z.object({
  id: z.string().min(1).max(64),
  name: z.string().max(240).default(""),
  role: z.string().max(240).default(""),
  start_date: z.string().max(32).default(""),
  end_date: z.string().max(32).default(""),
  tech_stack: z.array(z.string().max(240)).max(30).default([]),
  bullets: z.array(ResumeBulletSchema).max(20).default([]),
}).strict();

const SkillEntrySchema = z.object({
  id: z.string().min(1).max(64),
  category: z.string().max(240).default(""),
  items: z.string().max(1000).default(""),
}).strict();

const AwardEntrySchema = z.object({
  id: z.string().min(1).max(64),
  title: z.string().max(240).default(""),
  date: z.string().max(32).default(""),
  detail: z.string().max(500).default(""),
}).strict();

const ResumeContentObjectSchema = z.object({
  basics: ResumeBasicsSchema.prefault({}),
  section_order: z.array(ResumeSectionIdSchema).length(5).default([...RESUME_SECTION_IDS]),
  education: z.array(EducationEntrySchema).max(30).default([]),
  internships: z.array(InternshipEntrySchema).max(30).default([]),
  projects: z.array(ProjectEntrySchema).max(30).default([]),
  skills: z.array(SkillEntrySchema).max(30).default([]),
  awards: z.array(AwardEntrySchema).max(30).default([]),
}).strict();

export const ResumeContentSchema = ResumeContentObjectSchema.superRefine((content, context) => {
  if (new Set(content.section_order).size !== RESUME_SECTION_IDS.length) {
    context.addIssue({ code: z.ZodIssueCode.custom, message: "section_order must contain each section once" });
  }
});

export const ResumeStyleConfigSchema = z.object({
  font_family: z.enum(["noto-sans", "noto-serif"]).default("noto-sans"),
  font_size_pt: z.number().min(8.8).max(14).default(10),
  line_height: z.number().min(1.15).max(1.8).default(1.42),
  page_margin_mm: z.number().int().min(8).max(24).default(14),
  accent_color: z.string().regex(/^#[0-9A-Fa-f]{6}$/).default("#0F3D3E"),
  smart_one_page: z.boolean().default(true),
}).strict();

export const ResumeCreateSchema = z.object({
  title: z.string().min(1).max(120).default("我的简历"),
  template_id: ResumeTemplateIdSchema.default("atelier-clean"),
  target_job_id: z.string().uuid().nullable().optional(),
  content_json: ResumeContentSchema.prefault({}),
  style_config: ResumeStyleConfigSchema.prefault({}),
}).strict();

export type ResumeTemplateId = z.infer<typeof ResumeTemplateIdSchema>;
export type ResumeSectionId = z.infer<typeof ResumeSectionIdSchema>;
export type ResumeContent = z.infer<typeof ResumeContentSchema>;
export type ResumeStyleConfig = z.infer<typeof ResumeStyleConfigSchema>;
export type ResumeBullet = ResumeContent["internships"][number]["bullets"][number];
export type ResumeTemplateIdValue = (typeof RESUME_TEMPLATE_IDS)[number];
export type EducationEntry = ResumeContent["education"][number];
export type InternshipEntry = ResumeContent["internships"][number];
export type ProjectEntry = ResumeContent["projects"][number];
export type SkillEntry = ResumeContent["skills"][number];
export type AwardEntry = ResumeContent["awards"][number];

export interface ResumeRecord {
  id: string;
  user_id: string;
  title: string;
  template_id: ResumeTemplateId;
  target_job_id: string | null;
  target_job?: { id: string; company: string; title: string } | null;
  content_json: ResumeContent;
  style_config: ResumeStyleConfig;
  version: number;
  is_primary: boolean;
  pending_suggestions_count?: number;
  pending_suggestions?: Array<{
    id: string;
    section_path: string;
    suggestion_type: string;
    original_text: string;
    suggested_text: string | null;
    reason: string;
    evidence_source: Record<string, unknown>;
  }>;
  created_at?: string;
  updated_at?: string;
}

export interface ResumeRevisionRecord {
  id: string;
  version: number;
  content_json: ResumeContent;
  change_summary: string | null;
  created_at: string;
}

export type ResumeSavePayload = Pick<
  ResumeRecord,
  "title" | "template_id" | "target_job_id" | "content_json" | "style_config"
>;

export function reorderResumeSections(
  sections: readonly ResumeSectionId[],
  activeId: ResumeSectionId,
  overId: ResumeSectionId,
): ResumeSectionId[] {
  const from = sections.indexOf(activeId);
  const to = sections.indexOf(overId);
  if (from < 0 || to < 0 || from === to) return [...sections];
  const reordered = [...sections];
  reordered.splice(to, 0, reordered.splice(from, 1)[0]);
  return reordered;
}
