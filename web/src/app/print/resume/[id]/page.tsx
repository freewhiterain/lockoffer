import { Suspense } from "react";

import { ResumePrintPage } from "@/components/resume/ResumePrintPage";

export default async function SignedResumePrintRoute({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ token?: string }>;
}) {
  const [{ id }, { token }] = await Promise.all([params, searchParams]);
  return <Suspense fallback={<main className="resume-print-loading">正在准备打印页面…</main>}><ResumePrintPage resumeId={id} token={token ?? ""} /></Suspense>;
}
