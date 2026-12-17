"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { Mic, Square, Volume2, VolumeX } from "lucide-react";
import { createMicMonitor, fetchTtsAudioBlob, transcribeAudioBlob } from "@/lib/voice";
import { formatClock } from "@/lib/format";
import type { SpeechSettings } from "@/lib/types";
import { Notice } from "@/components/kit";
import { message, useData } from "./shared";
import s from "./practice.module.css";

type Recognition = {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: (event: { results: ArrayLike<{ 0: { transcript: string } }> }) => void;
  onerror: () => void;
  onend: () => void;
  start: () => void;
  stop: () => void;
};
type RecognitionApi = new () => Recognition;
export type VoicePreferences = { autoRead: boolean; autoSubmit: boolean; autoVad?: boolean };
type VoiceProps = {
  preferences: VoicePreferences;
  updatePreferences: (next: VoicePreferences) => void;
  question: string;
  draft: string;
  setDraft: (text: string) => void;
  submit: (text: string) => void;
  busy: boolean;
  onActive: (active: boolean) => void;
};
export default function VoiceAnswer({
  question,
  draft,
  setDraft,
  submit,
  busy,
  onActive,
  preferences,
  updatePreferences,
}: VoiceProps) {
  const speech = useData<SpeechSettings>("/settings/speech");
  const [error, setError] = useState("");
  const [phase, setPhase] = useState<"idle" | "listening" | "opening" | "transcribing">("idle");
  const [speaking, setSpeaking] = useState(false);
  const { autoRead, autoSubmit } = preferences;
  const autoVad = preferences.autoVad ?? speech.data?.auto_vad ?? true;
  const [level, setLevel] = useState(0);
  const [seconds, setSeconds] = useState(0);
  const endRecording = useRef<() => void>(() => {});
  const endPlayback = useRef<() => void>(() => {});
  const live = useRef(true);
  const recording = phase === "listening";
  const active = phase !== "idle";
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
      endRecording.current();
      endPlayback.current();
    };
  }, []);
  useEffect(() => {
    if (!recording) return;
    const id = window.setInterval(() => setSeconds((t) => t + 1), 1000);
    return () => window.clearInterval(id);
  }, [recording]);

  const speak = useCallback(
    async (config: SpeechSettings) => {
      endPlayback.current();
      let cancelled = false;
      setError("");
      setSpeaking(true);
      const finish = () => {
        endPlayback.current();
        if (live.current) setSpeaking(false);
      };
      endPlayback.current = () => {
        cancelled = true;
      };
      if (config.tts_provider !== "browser") {
        try {
          const blob = await fetchTtsAudioBlob(question, {
            voice: config.tts_voice,
            rate: config.tts_rate,
          });
          if (cancelled) return;
          const url = URL.createObjectURL(blob);
          const audio = new Audio(url);
          endPlayback.current = () => {
            cancelled = true;
            audio.pause();
            audio.onended = null;
            audio.onerror = null;
            URL.revokeObjectURL(url);
          };
          audio.onended = finish;
          audio.onerror = finish;
          await audio.play();
          return;
        } catch {
          if (cancelled) return;
          endPlayback.current();
        }
      }
      if (window.speechSynthesis && window.SpeechSynthesisUtterance) {
        const voice = new SpeechSynthesisUtterance(question);
        voice.lang = "zh-CN";
        const rate = Number.parseFloat(config.tts_rate);
        if (Number.isFinite(rate)) voice.rate = Math.min(2, Math.max(0.5, 1 + rate / 100));
        endPlayback.current = () => {
          voice.onend = null;
          voice.onerror = null;
          window.speechSynthesis.cancel();
        };
        voice.onend = finish;
        voice.onerror = finish;
        window.speechSynthesis.speak(voice);
      } else {
        setError("当前无法朗读，请查看文字题目。");
        finish();
      }
    },
    [question],
  );
  useEffect(() => {
    if (autoRead && speech.data) void speak(speech.data);
    return () => endPlayback.current();
  }, [autoRead, speech.data, speak]);
  function stopPlayback() {
    endPlayback.current();
    setSpeaking(false);
  }
  function change(next: typeof phase) {
    setPhase(next);
    onActive(next !== "idle");
  }
  async function record() {
    if (!speech.data || active || busy) return;
    const config = speech.data;
    stopPlayback();
    setError("");
    setSeconds(0);
    change("opening");
    const merge = (text: string) => [draft.trim(), text.trim()].filter(Boolean).join("\n");
    function done(text: string) {
      if (!live.current) return;
      change("idle");
      setLevel(0);
      if (!text.trim()) {
        setError("没有识别到语音，可以重试或直接输入。");
        return;
      }
      const updated = merge(text);
      setDraft(updated);
      if (autoSubmit && updated.length <= 10000) submit(updated);
    }
    let stream: MediaStream | undefined;
    try {
      if (config.asr_provider === "browser") {
        const api = window as Window & {
          SpeechRecognition?: RecognitionApi;
          webkitSpeechRecognition?: RecognitionApi;
        };
        const Speech = api.SpeechRecognition ?? api.webkitSpeechRecognition;
        if (!Speech)
          throw new Error("当前浏览器不支持语音识别，可以切换到文字作答，或在设置里更换语音服务。");
        const recognition = new Speech();
        recognition.lang = "zh-CN";
        recognition.continuous = !autoVad;
        recognition.interimResults = true;
        let transcript = "";
        recognition.onresult = (event) => {
          transcript = Array.from(event.results, (chunk) => chunk[0].transcript).join("");
          if (live.current) setDraft(merge(transcript));
        };
        recognition.onerror = () => {
          recognition.onend = () => {};
          endRecording.current = () => {};
          if (live.current) {
            change("idle");
            setError("语音识别中断，请检查麦克风权限。");
          }
        };
        recognition.onend = () => {
          endRecording.current = () => {};
          done(transcript);
        };
        recognition.start();
        endRecording.current = () => {
          endRecording.current = () => {};
          recognition.stop();
        };
        change("listening");
        return;
      }
      if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder)
        throw new Error("当前设备无法录音，可以改用文字作答。");
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!live.current) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      const recorder = new MediaRecorder(stream);
      const chunks: Blob[] = [];
      let size = 0;
      let captureFailed = false;
      const limit = 25 * 1024 * 1024;
      const monitor = createMicMonitor(stream, {
        enabled: autoVad,
        silenceMs: config.vad_silence_ms,
        onLevel: setLevel,
        onSilence: () => endRecording.current(),
      });
      endRecording.current = () => {
        if (recorder.state === "recording") recorder.stop();
        monitor.stop();
      };
      recorder.ondataavailable = (e) => {
        if (!e.data.size) return;
        chunks.push(e.data);
        size += e.data.size;
        if (size > limit) endRecording.current();
      };
      recorder.onerror = () => {
        captureFailed = true;
        monitor.stop();
      };
      recorder.onstop = async () => {
        endRecording.current = () => {};
        monitor.stop();
        if (!live.current) return;
        change("transcribing");
        try {
          if (captureFailed) throw new Error("录音中断，请检查麦克风或切换文字作答。");
          if (!size) throw new Error("没有录到声音，请检查麦克风后重试。");
          if (size > limit) throw new Error("单次回答不能超过 25 MiB，请缩短录音后重试。");
          const blob = new Blob(chunks, { type: recorder.mimeType });
          const suffix = recorder.mimeType.includes("mp4")
            ? "m4a"
            : recorder.mimeType.includes("ogg")
              ? "ogg"
              : "webm";
          const result = await transcribeAudioBlob(blob, {
            provider: config.asr_provider,
            filename: "answer." + suffix,
          });
          done(result.text);
        } catch (e) {
          if (live.current) {
            setError(message(e));
            change("idle");
          }
        }
      };
      recorder.start(1000);
      change("listening");
    } catch (e) {
      stream?.getTracks().forEach((t) => t.stop());
      endRecording.current();
      if (live.current) {
        setError(message(e));
        change("idle");
      }
    }
  }
  if (speech.error) return <Notice retry={speech.reload}>{speech.error}</Notice>;
  return (
    <div className="stack">
      <div className={s.wave} aria-hidden>
        {Array.from({ length: 48 }, (_, i) => (
          <i
            key={i}
            style={{
              height:
                5 +
                (recording ? level * 40 : 12) *
                  Math.abs(Math.sin((i + 1) * 1.27) * Math.cos(i * 0.38)),
            }}
          />
        ))}
      </div>
      <div className="between">
        <div className="row">
          <button
            type="button"
            className="button secondary"
            disabled={busy || !speech.data || (active && !recording)}
            onClick={() => (recording ? endRecording.current() : void record())}
          >
            {recording ? (
              <>
                <Square size={15} />
                结束录音 · {formatClock(seconds)}
              </>
            ) : (
              <>
                <Mic size={16} />
                {phase === "opening"
                  ? "请求权限…"
                  : phase === "transcribing"
                    ? "识别中…"
                    : "开始录音"}
              </>
            )}
          </button>
          <button
            className={s.link}
            disabled={busy || active || !speech.data}
            onClick={() => (speaking ? stopPlayback() : speech.data && void speak(speech.data))}
          >
            {speaking ? (
              <>
                <VolumeX size={17} />
                停止朗读
              </>
            ) : (
              <>
                <Volume2 size={17} />
                朗读题目
              </>
            )}
          </button>
        </div>
        <small>
          {speech.data?.asr_provider === "browser"
            ? "浏览器识别"
            : speech.data
              ? "语音服务转写"
              : "正在读取语音偏好"}
        </small>
      </div>
      <div className="row">
        <label>
          <input
            type="checkbox"
            checked={autoRead}
            disabled={active || busy}
            onChange={(e) => {
              stopPlayback();
              updatePreferences({ ...preferences, autoRead: e.target.checked });
            }}
          />
          自动读题
        </label>
        <label>
          <input
            type="checkbox"
            disabled={active || busy || !speech.data}
            checked={autoVad}
            onChange={(e) => updatePreferences({ ...preferences, autoVad: e.target.checked })}
          />
          停顿后结束录音
        </label>
        <label>
          <input
            type="checkbox"
            disabled={active || busy}
            checked={autoSubmit}
            onChange={(e) => updatePreferences({ ...preferences, autoSubmit: e.target.checked })}
          />
          识别后自动提交
        </label>
      </div>
      {error && <Notice>{error}</Notice>}
    </div>
  );
}
