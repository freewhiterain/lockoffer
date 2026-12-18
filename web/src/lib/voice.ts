import { apiBlobRequest, apiRequest } from "./api";

export interface TranscribeResult {
  text: string;
  provider: string;
  model: string;
  latency_ms: number;
}

export async function fetchTtsAudioBlob(
  text: string,
  options: { accessToken?: string; voice?: string; rate?: string; signal?: AbortSignal } = {},
): Promise<Blob> {
  return apiBlobRequest("/speech/tts", {
    method: "POST",
    accessToken: options.accessToken,
    signal: options.signal,
    body: JSON.stringify({
      text,
      voice: options.voice,
      rate: options.rate,
    }),
  });
}

export async function transcribeAudioBlob(
  blob: Blob,
  options: { accessToken?: string; filename?: string; provider?: string; signal?: AbortSignal } = {},
): Promise<TranscribeResult> {
  const form = new FormData();
  form.append("file", blob, options.filename ?? "voice-answer.webm");
  if (options.provider) {
    form.append("provider", options.provider);
  }
  return apiRequest<TranscribeResult>("/speech/transcribe", {
    method: "POST",
    accessToken: options.accessToken,
    signal: options.signal,
    body: form,
  });
}

export interface MicMonitorHandle {
  setEnabled: (enabled: boolean) => void;
  stop: () => void;
}

export interface MicMonitorOptions {
  enabled?: boolean;
  silenceMs?: number;
  onLevel?: (level: number) => void;
  onSilence?: () => void;
}

/**
 * Pure-browser Web Audio API RMS energy monitor (0 KB model deployment).
 * Emits normalized mic volume levels and triggers `onSilence` after the user
 * speaks and pauses for `silenceMs`.
 */
export function createMicMonitor(
  stream: MediaStream,
  options: MicMonitorOptions = {},
): MicMonitorHandle {
  const AudioCtx =
    typeof window !== "undefined"
      ? window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
      : undefined;

  if (!AudioCtx) {
    return {
      setEnabled() {},
      stop() {
        stream.getTracks().forEach((track) => track.stop());
      },
    };
  }

  const context = new AudioCtx();
  let analyser: AnalyserNode;
  try {
    analyser = context.createAnalyser();
    analyser.fftSize = 1024;
    context.createMediaStreamSource(stream).connect(analyser);
  } catch (error) {
    void context.close();
    throw error;
  }

  const samples = new Float32Array(analyser.fftSize);
  let frame = 0;
  let stopped = false;
  let hasSpoken = false;
  let quietSince: number | null = null;
  let silenceTriggered = false;
  let enabled = options.enabled ?? true;
  const startThreshold = 0.024;
  const quietThreshold = 0.013;

  const tick = () => {
    if (stopped) return;
    analyser.getFloatTimeDomainData(samples);
    let sum = 0;
    for (let i = 0; i < samples.length; i += 1) {
      sum += samples[i] * samples[i];
    }
    const rms = Math.sqrt(sum / samples.length);
    options.onLevel?.(Math.min(1, Math.max(0, rms * 8)));

    if (enabled && !silenceTriggered) {
      if (rms > startThreshold) {
        hasSpoken = true;
        quietSince = null;
      } else if (hasSpoken && rms < quietThreshold) {
        quietSince ??= performance.now();
        if (performance.now() - quietSince >= (options.silenceMs ?? 2000)) {
          silenceTriggered = true;
          options.onSilence?.();
        }
      } else {
        quietSince = null;
      }
    }
    if (!stopped) frame = window.requestAnimationFrame(tick);
  };

  frame = window.requestAnimationFrame(tick);

  return {
    setEnabled(next: boolean) {
      enabled = next;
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
