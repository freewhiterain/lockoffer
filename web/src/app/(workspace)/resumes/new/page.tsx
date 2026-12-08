import { ResumeCreateClient } from "@/components/resume/ResumeCreateClient";
import { RESUME_TEMPLATE_IDS, type ResumeTemplateId } from "@/lib/resume-schema";

export default async function NewResumePage({ searchParams }: { searchParams: Promise<{ template?: string }> }) {
  const { template } = await searchParams;
  const initialTemplate = RESUME_TEMPLATE_IDS.includes(template as ResumeTemplateId) ? template as ResumeTemplateId : "atelier-clean";
  return <ResumeCreateClient initialTemplate={initialTemplate} />;
}
