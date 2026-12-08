import { API_BASE_URL } from "@/lib/api";

export type InterviewType = "tech_1" | "tech_2" | "comprehensive" | "hr";
export type InterviewMode = "text" | "voice";

export interface InterviewHomeSummary {
  memory_summary: {
    assessed_topics: number;
    at_risk_topics: number;
    gap_topics: number;
    mastered_topics: number;
  };
  issues: Array<{ topic_key: string; title: string; severity: string; status: string }>;
  continue_session: { id: string; status: string } | null;
  recommended_topic: { topic_key: string; label?: string } | null;
  sessions: Array<{
    id: string;
    status: "active" | "completed" | "cancelled";
    interview_type: InterviewType;
    total_score: number | null;
    verdict: string | null;
    created_at: string;
  }>;
}

export interface InterviewApplicationOption {
  id: string;
  company: string;
  title: string;
  stage: string;
}

export interface InterviewSessionPayload {
  session: {
    id: string;
    application_id: string | null;
    interview_type: InterviewType;
    days_until_interview: number | null;
    status: string;
    total_score: number | null;
    verdict: string | null;
    report: Record<string, unknown> | null;
    blueprint?: { mode?: InterviewMode } | null;
  };
  turns: InterviewTurn[];
  current_turn_id: string | null;
}

export interface InterviewTurn {
  id: string;
  turn_index: number;
  quota_type: string;
  topic_key: string;
  difficulty_level: number;
  question_text: string;
  followups: Array<{ question: string; answer: string }>;
  answer_text: string | null;
  score: number | null;
  evaluation: Record<string, unknown> | null;
  retry_question_text: string | null;
  retry_answer_text: string | null;
  retry_score: number | null;
  retry_diff_summary: string | null;
  status: "active" | "completed";
}

export interface InterviewRetryComparison {
  turn_id: string;
  topic_key: string;
  initial_score: number;
  retry_score: number;
  delta: number;
  initial_answer: string | null;
  retry_answer: string | null;
  diff_summary: string;
  initial_evaluation: Record<string, unknown>;
  retry_evaluation: Record<string, unknown>;
}

export interface SprintPackContent {
  application_id: string;
  company: string;
  job_title: string;
  generated_at: string;
  hours_until_interview: number | null;
  top_questions: Array<{
    topic_key: string;
    topic_label: string;
    question_text: string;
    answer_skeleton: string[];
  }>;
  rescue_cards: Array<{
    topic_key: string;
    topic_label: string;
    status: string;
    severity: string;
    tips: string[];
  }>;
  resume_metrics: string[];
  reverse_questions: string[];
}

export interface SprintPackResponse {
  id: string;
  application_id: string;
  content: SprintPackContent;
  created_at: string;
  updated_at: string;
}

export interface InterviewStrategyPreview {
  days_until: number;
  target_weight: number;
  exploration: number;
  mode: "explore" | "balanced" | "sprint";
}

export function previewInterviewStrategy(daysUntil: number | null): InterviewStrategyPreview {
  const days = daysUntil === null ? 21 : Math.max(0, daysUntil);
  return {
    days_until: days,
    target_weight: Math.round((1 + 2 * Math.exp(-days / 14)) * 1000) / 1000,
    exploration: days <= 3 ? 0 : Math.round(Math.min(1, days / 14) * 1000) / 1000,
    mode: days <= 3 ? "sprint" : days <= 14 ? "balanced" : "explore",
  };
}

export function interviewTypeLabel(value: InterviewType): string {
  const labels: Record<InterviewType, string> = {
    tech_1: "技术一面",
    tech_2: "技术二面",
    comprehensive: "综合面试",
    hr: "HR 面",
  };
  return labels[value];
}

export interface InterviewSseEvent {
  event: string;
  data: Record<string, unknown>;
}

export function parseInterviewEvents(source: string): InterviewSseEvent[] {
  return source
    .split(/\r?\n\r?\n/)
    .map((block) => {
      const event = block.match(/^event:\s*(.+)$/m)?.[1]?.trim();
      const data = block.match(/^data:\s*(.+)$/m)?.[1];
      if (!event || !data) return null;
      try {
        const parsed: unknown = JSON.parse(data);
        return parsed && typeof parsed === "object"
          ? { event, data: parsed as Record<string, unknown> }
          : null;
      } catch {
        return null;
      }
    })
    .filter((event): event is InterviewSseEvent => event !== null);
}

export async function submitInterviewAnswer(
  sessionId: string,
  turnId: string,
  answerText: string,
  accessToken: string,
): Promise<InterviewSseEvent[]> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/interviews/sessions/${sessionId}/turns/${turnId}/answer`, {
      method: "POST",
      headers: { Authorization: `Bearer ${accessToken}`, "Content-Type": "application/json" },
      body: JSON.stringify({ answer_text: answerText }),
    });
  } catch {
    throw new Error("无法连接 LockOffer 服务，请稍后重试");
  }
  if (!response.ok) {
    let message = "回答提交失败，请稍后重试";
    try {
      const payload = await response.json() as { message?: string };
      message = payload.message ?? message;
    } catch {
      // Keep the actionable fallback when the server does not return JSON.
    }
    throw new Error(message);
  }
  return parseInterviewEvents(await response.text());
}
