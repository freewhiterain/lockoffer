import type { InterviewPromptTarget } from "./api";
import { trialTranscript } from "./trialVoice";
import { startDictation } from "./dictation";
import type { SpeechSettings } from "./types";
import { createMicMonitor, transcribeAudioBlob } from "./voice";

type Capture = {
  useTrial?: boolean;
  signal: AbortSignal;
  autoVad: boolean;
  prepareReadAloud?: boolean;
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
  onspeechstart: (() => void) | null;
  onspeechend: (() => void) | null;
  onresult: ((event: { results: ArrayLike<RecognitionResult> }) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
};
type RecognitionApi = new () => Recognition;

async function recognizeInBrowser(capture: Capture, silenceMs = 2000): Promise<Transcript> {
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
  // A single-utterance recognizer can end and submit after the first sentence.
  recognition.continuous = true;
  recognition.interimResults = true;
  let finalText = "";
  let interim = "";
  let resumedBeforeFinal = false;
  let finishing = false;
  let ended = false;
  let pause: ReturnType<typeof setTimeout> | undefined;
  let stopTimeout: ReturnType<typeof setTimeout> | undefined;
  const transcript = (incomplete: boolean): Transcript => ({
    text: finalText,
    warning: incomplete
      ? finalText.trim()
        ? "仅保留已确认的文字，请核对后手动提交。"
        : "语音未能定稿，草稿未更改，请重试或直接输入。"
      : undefined,
  });
  try {
    return await new Promise<Transcript>((resolve, reject) => {
      signal.onabort = () => reject(signal.reason);
      const finish = () => {
        if (finishing || signal.aborted || ended) return;
        finishing = true;
        clearTimeout(pause);
        onFinishing();
        // Some engines never send an end event after stop(). In that case
        // release the recognizer and keep confirmed words for review only.
        stopTimeout = setTimeout(() => resolve(transcript(true)), 5000);
        try {
          recognition.stop();
        } catch (error) {
          reject(error);
        }
      };
      const cancelPause = () => {
        clearTimeout(pause);
        pause = undefined;
      };
      const waitForPause = () => {
        if (autoVad && !finishing && !signal.aborted && !ended && (finalText + interim).trim())
          pause ??= setTimeout(finish, silenceMs);
      };
      recognition.onstart = () => {
        if (signal.aborted || ended) return;
        onListening(finish);
      };
      recognition.onspeechstart = () => {
        // A pending interim can be confirmed while the next utterance is
        // already in progress. Only its own speechend can establish silence.
        if (pause !== undefined && interim.trim()) resumedBeforeFinal = true;
        cancelPause();
      };
      recognition.onspeechend = () => {
        resumedBeforeFinal = false;
        waitForPause();
      };
      recognition.onresult = ({ results }) => {
        if (signal.aborted || ended) return;
        // Each event replaces the mutable suffix of the full recognition result.
        const parts = Array.from(results);
        const previousFinal = finalText;
        const previousInterim = interim;
        finalText = parts.filter((part) => part.isFinal).map((part) => part[0].transcript).join("");
        interim = parts.filter((part) => !part.isFinal).map((part) => part[0].transcript).join("");
        if (finalText === previousFinal && interim === previousInterim) return;
        onPreview(finalText + interim);
        // Some engines only report speechend when shutting down. A new final
        // can signal a pause, but confirming an interim mustn't restart it.
        if (interim.trim() || !previousInterim.trim()) cancelPause();
        if (!interim.trim() && !resumedBeforeFinal) waitForPause();
      };
      recognition.onerror = () => {
        ended = true;
        if (finalText.trim()) resolve(transcript(true));
        else reject(new Error("语音识别中断，请检查麦克风权限。"));
      };
      recognition.onend = () => {
        ended = true;
        resolve(transcript(!!interim.trim() || !finishing));
      };
      recognition.start();
    });
  } finally {
    clearTimeout(pause);
    clearTimeout(stopTimeout);
    signal.onabort = null;
    recognition.onspeechstart = recognition.onspeechend = null;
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
  let timer: number | undefined;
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
      if (capture.useTrial) timer = window.setTimeout(finish, 119000);
      onListening(finish);
    });
  } finally {
    signal.onabort = null;
    window.clearTimeout(timer);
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
  capture.signal.throwIfAborted();
  if (capture.useTrial && config.trial_seconds) {
    const blob = await recordAudio(config, capture);
    capture.signal.throwIfAborted();
    return trialTranscript(blob, target.sessionId, capture.signal);
  }
  if (config.qwen_dictation) {
    if (!config.qwen_available) throw new Error("当前账号未开通千问听写，请在语音设置中关闭实时听写。");
    return startDictation(target, {
      ...capture,
      silenceMs: config.vad_silence_ms,
      prepareReadAloud: capture.prepareReadAloud && config.qwen_read_aloud === true,
    });
  }
  if (config.asr_provider === "browser") return recognizeInBrowser(capture, config.vad_silence_ms);
  const blob = await recordAudio(config, capture);
  capture.signal.throwIfAborted();
  const suffix = blob.type.includes("mp4") ? "m4a" : blob.type.includes("ogg") ? "ogg" : "webm";
  return transcribeAudioBlob(blob, {
    provider: config.asr_provider,
    filename: "answer." + suffix,
    signal: capture.signal,
  });
}
