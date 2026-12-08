import type { ResumeRecord } from "@/lib/resume-schema";

export type ResumeAiReviewMode = "one_issue" | "full_review" | "rewrite_bullet";
export type ResumeAiStyle = "star" | "concise" | "polish";

export interface ResumeAiReviewRequest {
  mode: ResumeAiReviewMode;
  section_path?: string;
  instruction?: string;
  style?: ResumeAiStyle;
  ref_doc_ids?: string[];
}

export interface ResumeAiSuggestion {
  id: string;
  section_path: string;
  suggestion_type: string;
  original_text: string;
  suggested_text: string | null;
  reason: string;
  evidence_source: Record<string, unknown>;
  status: "pending" | "accepted" | "rejected";
}

export interface ResumeAiReviewResult {
  summary_note: string;
  suggestions: ResumeAiSuggestion[];
}

export interface JdMatchedItem {
  jd_requirement: string;
  resume_evidence: string;
  section_path: string;
}

export interface JdClarificationItem {
  jd_requirement: string;
  current_resume_text: string;
  section_path: string;
  suggested_rewrite: string;
  reason: string;
  evidence_quote: string;
  suggestion_id: string;
}

export interface JdRealGapItem {
  jd_requirement: string;
  topic_key: string;
  advice: string;
}

export interface JdMatchResult {
  summary_note: string;
  matched: JdMatchedItem[];
  needs_clarification: JdClarificationItem[];
  real_gaps: JdRealGapItem[];
}

export interface ResumeAiDecisionResult {
  suggestion: ResumeAiSuggestion;
  resume: ResumeRecord | null;
}
