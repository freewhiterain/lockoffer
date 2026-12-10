import { API_BASE_URL } from "@/lib/api";

export function apiBaseUrl(): string {
  return API_BASE_URL;
}

export interface TtsOptions {
  voice?: string;
  rate?: string;
}

export interface TranscriptionResult {
  text: string;
  provider: string;
  model: string;
  latency_ms: number;
}

export async function fetchTtsAudioBlob(text: string, token: string, options: TtsOptions = {}): Promise<Blob> {
  const response = await fetch(`${apiBaseUrl()}/speech/tts`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ text, voice: options.voice, rate: options.rate }),
  });
  if (!response.ok) throw new Error("语音合成暂不可用");
  const blob = await response.clone().blob();
  if (!blob.size) throw new Error("语音合成未返回音频");
  return blob;
}

export async function transcribeAudioBlob(blob: Blob, token: string, filename = "answer.webm"): Promise<TranscriptionResult> {
  const form = new FormData();
  form.append("file", blob, filename);
  const response = await fetch(`${apiBaseUrl()}/speech/transcribe`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    body: form,
  });
  if (!response.ok) throw new Error("语音转写失败，请检查语音引擎配置");
  const body = await response.json() as Record<string, unknown>;
  const data = body.data && typeof body.data === "object" ? body.data as Record<string, unknown> : body;
  return {
    text: String(data.text ?? data.transcript ?? ""),
    provider: String(data.provider ?? ""),
    model: String(data.model ?? ""),
    latency_ms: Number(data.latency_ms ?? 0),
  };
}

export interface MicMonitorOptions {
  onLevel?: (level: number) => void;
  onSilence?: () => void;
  silenceMs?: number;
  enabled?: boolean;
}

export interface MicMonitor {
  stop: () => void;
  setEnabled: (enabled: boolean) => void;
}

export function createMicMonitor(stream: MediaStream, options: MicMonitorOptions = {}): MicMonitor {
  const AudioContextConstructor = window.AudioContext
    ?? (window as Window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!AudioContextConstructor) return { stop: () => stream.getTracks().forEach((track) => track.stop()), setEnabled: () => undefined };

  const context = new AudioContextConstructor();
  const analyser = context.createAnalyser();
  analyser.fftSize = 2048;
  context.createMediaStreamSource(stream).connect(analyser);
  const samples = new Float32Array(analyser.fftSize);
  let frame = 0;
  let quietSince: number | null = null;
  let hasSpoken = false;
  let silenceTriggered = false;
  let stopped = false;
  let enabled = options.enabled ?? false;
  const thresholdStart = 0.025;
  const thresholdQuiet = 0.014;

  const measure = () => {
    if (stopped) return;
    analyser.getFloatTimeDomainData(samples);
    let sum = 0;
    for (const sample of samples) sum += sample * sample;
    const rms = Math.sqrt(sum / samples.length);
    options.onLevel?.(Math.min(1, Math.max(0, rms * 8)));

    if (enabled && !silenceTriggered) {
      if (rms > thresholdStart) {
        hasSpoken = true;
        quietSince = null;
      } else if (hasSpoken && rms < thresholdQuiet) {
        quietSince ??= performance.now();
        if (performance.now() - quietSince >= (options.silenceMs ?? 2000)) {
          silenceTriggered = true;
          options.onSilence?.();
        }
      } else {
        quietSince = null;
      }
    }
    frame = window.requestAnimationFrame(measure);
  };
  frame = window.requestAnimationFrame(measure);

  return {
    setEnabled(value) {
      enabled = value;
      quietSince = null;
    },
    stop() {
      if (stopped) return;
      stopped = true;
      window.cancelAnimationFrame(frame);
      void context.close();
      stream.getTracks().forEach((track) => track.stop());
    },
  };
}
