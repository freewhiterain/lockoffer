import { useCallback, useEffectEvent, useLayoutEffect, useRef, useState, type RefObject } from "react";
import type { InterviewPromptTarget } from "@/lib/api";
import { playQuestionAudio } from "@/lib/questionAudio";
import type { SpeechSettings } from "@/lib/types";
import { fetchTtsAudioBlob } from "@/lib/voice";

async function readAudio(question: string, config: SpeechSettings, signal: AbortSignal) {
  const blob = await fetchTtsAudioBlob(question, {
    voice: config.tts_voice,
    rate: config.tts_rate,
    signal,
  });
  signal.throwIfAborted();
  const url = URL.createObjectURL(blob);
  try {
    const audio = new Audio(url);
    await new Promise<void>((resolve, reject) => {
      signal.onabort = () => {
        audio.pause();
        resolve();
      };
      audio.onended = () => resolve();
      audio.onerror = () => reject(new Error("朗读音频无法播放"));
      audio.play().catch(reject);
    });
  } finally {
    signal.onabort = null;
    URL.revokeObjectURL(url);
  }
}

async function readInBrowser(question: string, config: SpeechSettings, signal: AbortSignal) {
  if (!window.speechSynthesis || !window.SpeechSynthesisUtterance)
    throw new Error("当前设备不支持朗读");
  const voice = new SpeechSynthesisUtterance(question);
  voice.lang = "zh-CN";
  const rate = Number.parseFloat(config.tts_rate);
  if (Number.isFinite(rate)) voice.rate = Math.min(2, Math.max(0.5, 1 + rate / 100));
  try {
    await new Promise<void>((resolve, reject) => {
      signal.onabort = () => {
        window.speechSynthesis.cancel();
        resolve();
      };
      voice.onend = () => resolve();
      voice.onerror = () => reject(new Error("浏览器朗读失败"));
      window.speechSynthesis.speak(voice);
    });
  } finally {
    signal.onabort = null;
    voice.onend = voice.onerror = null;
  }
}

async function readQuestion(
  target: InterviewPromptTarget,
  question: string,
  config: SpeechSettings,
  signal: AbortSignal,
) {
  if (config.qwen_read_aloud) {
    if (!config.qwen_available) throw new Error("当前账号未开通千问朗读，请在语音设置中关闭流式朗读。");
    return playQuestionAudio(target, signal, config.qwen_dictation === true);
  }
  if (config.tts_provider === "edge_tts") {
    try {
      await readAudio(question, config, signal);
      return;
    } catch {
      // Preserve the existing Edge fallback only while playback is still wanted.
      signal.throwIfAborted();
    }
  }
  return readInBrowser(question, config, signal);
}

export function useQuestionReader(
  { sessionId, turnId, step }: InterviewPromptTarget,
  question: string,
  config: SpeechSettings | undefined,
  autoRead: boolean,
  lastRead: RefObject<string | null>,
  setError: (error: string) => void,
  blocked = false,
) {
  const [speaking, setSpeaking] = useState(false);
  const playback = useRef<AbortController | null>(null);
  const key = [sessionId, turnId, step].join(".");
  const ready = !!config && !blocked && !!question.trim();
  const provider = config?.qwen_read_aloud
    ? (config.qwen_available ? "qwen" : "unavailable")
    : config?.tts_provider;

  const stopPlayback = useCallback(() => {
    playback.current?.abort();
    playback.current = null;
    setSpeaking(false);
  }, []);

  async function speak(automatic = false) {
    if (!ready || !config || playback.current) return;
    const controller = new AbortController();
    playback.current = controller;
    const { signal } = controller;
    try {
      // Let Strict Mode's cleanup or an immediate switch cancel an automatic
      // start before claiming the turn. Manual playback needs the user gesture.
      if (automatic) {
        await Promise.resolve();
        if (signal.aborted || lastRead.current === key) return;
      }
      if (provider !== "unavailable") lastRead.current = key;
      setSpeaking(true);
      setError("");
      await readQuestion({ sessionId, turnId, step }, question, config, signal);
    } catch (error) {
      if (!signal.aborted) {
        const detail = config.qwen_read_aloud && error instanceof Error && error.message;
        setError(detail || "当前无法朗读，请查看文字题目。");
      }
    } finally {
      if (!signal.aborted) {
        playback.current = null;
        setSpeaking(false);
      }
    }
  }

  // A new settings object or a changed recording preference must not interrupt
  // playback. Only the current prompt and its playback eligibility own it.
  const autoSpeak = useEffectEvent(() => void speak(true));
  useLayoutEffect(() => {
    if (autoRead && ready) autoSpeak();
    return stopPlayback;
  }, [key, provider, ready, autoRead, stopPlayback]);

  return { speaking, speak, stopPlayback };
}
