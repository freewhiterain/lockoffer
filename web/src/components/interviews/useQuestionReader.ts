import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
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
    return playQuestionAudio(target, signal);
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
) {
  const [speaking, setSpeaking] = useState(false);
  const playback = useRef<AbortController | null>(null);

  const stopPlayback = useCallback(() => {
    playback.current?.abort();
    playback.current = null;
    setSpeaking(false);
  }, []);

  const speak = useCallback(async () => {
    if (!config) return;
    playback.current?.abort();
    const controller = new AbortController();
    playback.current = controller;
    const { signal } = controller;
    setSpeaking(true);
    setError("");
    try {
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
  }, [sessionId, turnId, step, question, config, setError]);

  useEffect(() => {
    const key = [sessionId, turnId, step].join(".");
    if (!autoRead) lastRead.current = null;
    if (autoRead && config && (!config.qwen_read_aloud || lastRead.current !== key)) {
      // The session can remount this question after a lost answer acknowledgement.
      if (config.qwen_read_aloud) lastRead.current = key;
      void speak();
    }
    return () => playback.current?.abort();
  }, [autoRead, config, lastRead, sessionId, turnId, step, speak]);

  return { speaking, speak, stopPlayback };
}
