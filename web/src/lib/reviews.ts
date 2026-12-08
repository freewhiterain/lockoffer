export const MAX_AUDIO_UPLOAD_BYTES = 150 * 1024 * 1024;
export const SUPPORTED_AUDIO_EXTENSIONS = ["mp3", "m4a", "wav", "ogg", "webm"] as const;

export interface AudioReviewUploadResponse {
  session_id: string;
  job_id: string;
}

export interface AudioReviewJobStatus {
  id?: string;
  status: "pending" | "running" | "processing" | "completed" | "failed" | string;
  progress: number;
  error_message: string | null;
  result?: Record<string, unknown> | null;
}

export interface ReviewApplicationOption {
  id: string;
  company: string;
  title: string;
}

export interface AudioReviewTopicScore {
  turn_index: number;
  topic_key: string;
  topic_label: string;
  score: number;
  target_score: number;
  passed: boolean;
}

export interface AudioReviewAbilityScores {
  dimensions: string[];
  current: number[];
  historical_avg: number[];
}

export interface AudioReviewTrendPoint {
  date: string;
  score: number;
}

export interface AudioReviewMemoryUpdate {
  topic_key: string;
  topic_label: string;
  before: string;
  after: string;
  delta_text: string;
}

export interface AudioReviewTurn {
  turn_index: number;
  topic_key: string;
  topic_label: string;
  score: number;
  question_text: string;
  followups: string[];
  answer_text: string;
  quote: string | null;
  quote_verified: boolean;
  strengths: string[];
  blindspots: string[];
  reference_answer: string;
  used_fallback: boolean;
}

export interface AudioReviewReport {
  overall_score: number;
  previous_score: number | null;
  verdict: "strong" | "borderline" | "needs_focus";
  verdict_label: string;
  speech_stats: { duration_min: number; words_per_min: number; followup_count: number };
  topic_radar: AudioReviewTopicScore[];
  general_abilities: AudioReviewAbilityScores;
  mastery_trend: AudioReviewTrendPoint[];
  memory_updates: AudioReviewMemoryUpdate[];
  turns: AudioReviewTurn[];
}

export interface InterviewSessionReportResponse {
  session: {
    id: string;
    session_kind: string;
    interview_type: string;
    status: string;
    application_id: string | null;
    job_id: string | null;
    resume_id: string | null;
    total_score: number | null;
    verdict: string | null;
    created_at: string | null;
    completed_at: string | null;
  };
  source_reliability: number;
  report: AudioReviewReport;
  post_checklist: {
    asked_topics: string[];
    notes: string;
    updated_at?: string;
  } | null;
}

export function validateAudioFile(file: Pick<File, "name" | "size">): string | null {
  const extension = file.name.split(".").pop()?.toLowerCase();
  if (!extension || !SUPPORTED_AUDIO_EXTENSIONS.includes(extension as (typeof SUPPORTED_AUDIO_EXTENSIONS)[number])) {
    return "请选择 MP3、M4A、WAV、OGG 或 WEBM 格式的录音";
  }
  if (file.size === 0) return "录音文件为空，请选择有效录音";
  if (file.size > MAX_AUDIO_UPLOAD_BYTES) return "录音文件不能超过 150 MiB";
  return null;
}

export const AUDIO_REVIEW_STAGES = [
  { threshold: 0, label: "上传录音" },
  { threshold: 15, label: "语音转写" },
  { threshold: 45, label: "问答切分" },
  { threshold: 70, label: "能力评估" },
  { threshold: 88, label: "生成报告" },
] as const;
