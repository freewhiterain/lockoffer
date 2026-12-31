import { apiRequest } from "./api";

// Send raw signed 16-bit mono PCM. The server counts samples and writes its own WAV header.
export function monoPcm(buffer: {length: number; sampleRate: number; getChannelData(channel: number): Float32Array}) {
  if (!buffer.length || buffer.sampleRate !== 16000 || buffer.length > 120 * 16000) {
    throw new Error("请录制不超过 120 秒的回答");
  }
  const bytes = new ArrayBuffer(buffer.length * 2);
  const output = new DataView(bytes);
  const signal = buffer.getChannelData(0);
  for (let i = 0; i < signal.length; ++i) {
    const v = Math.max(-1, Math.min(1, signal[i]));
    output.setInt16(i * 2, Math.round(v * (v < 0 ? 32768 : 32767)), true);
  }
  return bytes;
}

export async function trialTranscript(blob: Blob, session: string, signal: AbortSignal) {
  const decoder = new OfflineAudioContext(1, 1, 16000);
  const audio = await decoder.decodeAudioData(await blob.arrayBuffer());
  signal.throwIfAborted();
  return apiRequest<{text: string; seconds: number}>(
    "/interviews/sessions/" + encodeURIComponent(session) + "/trial-transcribe",
    { method: "POST", headers: {"Content-Type":"application/octet-stream"}, body: monoPcm(audio), signal },
  );
}
