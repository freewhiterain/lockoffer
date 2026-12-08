"use client";

import { useParams } from "next/navigation";

import InterviewReportPage from "@/components/review/InterviewReportPage";

export default function InterviewReportRoute() {
  const params = useParams<{ sessionId: string }>();
  return <InterviewReportPage sessionId={params.sessionId} />;
}
