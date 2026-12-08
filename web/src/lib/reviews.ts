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
