import type { InterviewPromptTarget } from "./api";
import { startDictation } from "./dictation";
import type { SpeechSettings } from "./types";
import { createMicMonitor, transcribeAudioBlob } from "./voice";

type Capture = {
  signal: AbortSignal;
  autoVad: boolean;
  onListening: (finish: () => void) => void;
  onFinishing: () => void;
  onPreview: (text: string) => void;
  onLevel: (level: number) => void;
};

type Transcript = { text: string; warning?: string };

type RecognitionResult = { isFinal: boolean; 0: { transcript: string } };
type Recognition = {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onstart: (() => void) | null;
  onresult: ((event: { results: ArrayLike<RecognitionResult> }) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
};
type RecognitionApi = new () => Recognition;

async function recognizeInBrowser(capture: Capture): Promise<Transcript> {
  const api = window as Window & {
    SpeechRecognition?: RecognitionApi;
    webkitSpeechRecognition?: RecognitionApi;
  };
  const Speech = api.SpeechRecognition ?? api.webkitSpeechRecognition;
  if (!Speech)
    throw new Error("当前浏览器不支持语音识别，可以切换到文字作答，或在设置里更换语音服务。");

  const { signal, autoVad, onListening, onFinishing, onPreview } = capture;
  const recognition = new Speech();
  recognition.lang = "zh-CN";
  recognition.continuous = !autoVad;
  recognition.interimResults = true;
  let finalText = "";
  let interim = "";
  let finishing = false;
  let ended = false;
  try {
    return await new Promise<Transcript>((resolve, reject) => {
      signal.onabort = () => reject(signal.reason);
      recognition.onstart = () => {
        if (signal.aborted || ended) return;
        onListening(() => {
          if (finishing || signal.aborted || ended) return;
          finishing = true;
          onFinishing();
          try {
            recognition.stop();
          } catch (error) {
            reject(error);
          }
        });
      };
      recognition.onresult = ({ results }) => {
        if (signal.aborted || ended) return;
        // Each event replaces the mutable suffix of the full recognition result.
        const parts = Array.from(results);
        finalText = parts.filter((part) => part.isFinal).map((part) => part[0].transcript).join("");
        interim = parts.filter((part) => !part.isFinal).map((part) => part[0].transcript).join("");
        onPreview(finalText + interim);
      };
      recognition.onerror = () => {
        ended = true;
        reject(new Error("语音识别中断，请检查麦克风权限。"));
      };
      recognition.onend = () => {
        ended = true;
        const incomplete = interim.trim() || (!autoVad && !finishing);
        const warning = incomplete
          ? finalText.trim()
            ? "仅保留已确认的文字，请核对后手动提交。"
            : "语音未能定稿，草稿未更改，请重试或直接输入。"
          : undefined;
        resolve({ text: finalText, warning });
      };
      recognition.start();
    });
  } finally {
    signal.onabort = null;
    recognition.onstart = recognition.onresult = recognition.onend = recognition.onerror = null;
    if (!ended) recognition.abort();
  }
}

const recordingLimit = 25 * 1024 * 1024;

async function recordAudio(config: SpeechSettings, capture: Capture) {
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder)
    throw new Error("当前设备无法录音，可以改用文字作答。");

  const { signal, autoVad, onListening, onFinishing, onLevel } = capture;
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  let releaseRecorder: (() => void) | undefined;
  let monitor: ReturnType<typeof createMicMonitor> | undefined;
  let finishing = false;
  try {
    signal.throwIfAborted();
    const recorder = new MediaRecorder(stream);
    releaseRecorder = () => {
      recorder.ondataavailable = recorder.onstop = recorder.onerror = null;
      if (recorder.state === "recording") recorder.stop();
    };
    const finish = () => {
      if (finishing || signal.aborted || recorder.state !== "recording") return;
      finishing = true;
      onFinishing();
      recorder.stop();
    };
    monitor = createMicMonitor(stream, {
      enabled: autoVad,
      silenceMs: config.vad_silence_ms,
      onLevel,
      onSilence: finish,
    });
    return await new Promise<Blob>((resolve, reject) => {
      const chunks: Blob[] = [];
      let size = 0;
      signal.onabort = () => reject(signal.reason);
      recorder.ondataavailable = ({ data }) => {
        if (signal.aborted || !data.size) return;
        size += data.size;
        if (size > recordingLimit)
          reject(new Error("单次回答不能超过 25 MiB，请缩短录音后重试。"));
        else chunks.push(data);
      };
      recorder.onerror = () => reject(new Error("录音中断，请检查麦克风或切换文字作答。"));
      recorder.onstop = () => {
        if (!finishing) reject(new Error("录音意外中断，请重试或切换文字作答。"));
        else if (!size) reject(new Error("没有录到声音，请检查麦克风后重试。"));
        else resolve(new Blob(chunks, { type: recorder.mimeType }));
      };
      recorder.start(1000);
      onListening(finish);
    });
  } finally {
    signal.onabort = null;
    if (monitor) monitor.stop();
    else stream.getTracks().forEach((track) => track.stop());
    releaseRecorder?.();
  }
}

// Transcription never submits an answer. The caller owns the editable draft.
export async function captureVoice(
  config: SpeechSettings,
  target: InterviewPromptTarget,
  capture: Capture,
): Promise<Transcript> {
  if (config.qwen_dictation) {
    if (!config.qwen_available) throw new Error("当前账号未开通千问听写，请在语音设置中关闭实时听写。");
    return startDictation(target, { ...capture, silenceMs: config.vad_silence_ms });
  }
  if (config.asr_provider === "browser") return recognizeInBrowser(capture);
  const blob = await recordAudio(config, capture);
  capture.signal.throwIfAborted();
  const suffix = blob.type.includes("mp4") ? "m4a" : blob.type.includes("ogg") ? "ogg" : "webm";
  return transcribeAudioBlob(blob, {
    provider: config.asr_provider,
    filename: "answer." + suffix,
    signal: capture.signal,
  });
}
