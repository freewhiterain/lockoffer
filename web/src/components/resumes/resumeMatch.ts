import type { DocumentContent, Suggestion } from "./templates";

export type Evidence = {
  jd_requirement: string;
  section_path?: string;
  section_label?: string;
};

type Clarification = Evidence & {
  suggestion_id: string | null;
  section_path: string;
  current_resume_text: string;
  reason: string;
  suggested_rewrite: string | null;
  evidence_quote: string;
};

export type Gap = { jd_requirement: string; advice: string; topic_key: string | null };
export type Analysis = {
  copy_proof?: string;
  summary_note: string;
  matched: (Evidence & { resume_evidence: string })[];
  needs_clarification: Clarification[];
  unresolved?: { jd_requirement: string; reason: string }[];
  real_gaps: Gap[];
};

export function mergeSuggestions(result: Analysis, existing: Suggestion[] = []) {
  const pending = new Map<string, Suggestion>();
  for (const item of result.needs_clarification) {
    if (!item.suggestion_id || !item.suggested_rewrite?.trim()) continue;
    pending.set(item.suggestion_id, {
      id: item.suggestion_id,
      section_path: item.section_path,
      reason: item.reason,
      original_text: item.current_resume_text,
      suggested_text: item.suggested_rewrite,
      evidence_source: { type: "resume", quote: item.evidence_quote },
      suggestion_type: "jd_match",
    });
  }
  return [...pending.values(), ...existing.filter((item) => !pending.has(item.id))];
}

// A save can return a new copy of unchanged content, e.g. after changing the font.
export type Snapshot<T> = { content: DocumentContent; value: T };

export function forContent<T>(snapshot: Snapshot<T> | undefined, content: DocumentContent) {
  if (!snapshot) return;
  if (snapshot.content === content || JSON.stringify(snapshot.content) === JSON.stringify(content)) {
    return snapshot.value;
  }
}
