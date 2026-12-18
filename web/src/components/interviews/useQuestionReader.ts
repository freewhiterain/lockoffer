import { useCallback, useEffect, useRef, useState } from "react";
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

export function useQuestionReader(
  question: string,
  config: SpeechSettings | undefined,
  autoRead: boolean,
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
      if (config.tts_provider !== "browser") {
        try {
          await readAudio(question, config, signal);
          return;
        } catch {
          // Only fall back if the user still wants to hear this question.
          if (signal.aborted) return;
        }
      }
      await readInBrowser(question, config, signal);
    } catch {
      if (!signal.aborted) setError("当前无法朗读，请查看文字题目。");
    } finally {
      if (!signal.aborted) {
        playback.current = null;
        setSpeaking(false);
      }
    }
  }, [question, config, setError]);

  useEffect(() => {
    if (autoRead) void speak();
    return () => playback.current?.abort();
  }, [autoRead, speak]);

  return { speaking, speak, stopPlayback };
}
