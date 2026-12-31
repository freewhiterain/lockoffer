"use client";

import React, { useEffect, useRef, useState } from "react";
import { Mic, Square, Volume2, VolumeX } from "lucide-react";
import { captureVoice } from "@/lib/voiceCapture";
import type { InterviewPromptTarget } from "@/lib/api";
import { formatClock } from "@/lib/format";
import type { SpeechSettings } from "@/lib/types";
import { Notice } from "@/components/kit";
import { message, useData } from "./shared";
import { useQuestionReader } from "./useQuestionReader";
import s from "./practice.module.css";

export type VoicePreferences = { autoRead: boolean; autoSubmit: boolean; autoVad?: boolean };
type VoiceProps = {
  target: InterviewPromptTarget;
  speechState?: Pick<ReturnType<typeof useData<SpeechSettings>>, "data" | "error" | "reload">;
  lastRead: React.RefObject<string | null>;
  preferences: VoicePreferences;
  updatePreferences: (next: VoicePreferences) => void;
  question: string;
  draft: string;
  setDraft: (text: string) => void;
  submit: (text: string) => void;
  busy: boolean;
  onActive: (active: boolean) => void;
};

function speechLabel(config?: SpeechSettings) {
  if (!config) return "正在读取语音偏好";
  const regular = config.asr_provider === "browser" ? "浏览器识别" : "语音服务转写";
  const input = config.qwen_dictation ? "千问实时听写 · 最长 3 分钟" : regular;
  return config.qwen_read_aloud ? input + " · 千问朗读" : input;
}

export default function VoiceAnswer({
  target,
  speechState,
  lastRead,
  question,
  draft,
  setDraft,
  submit,
  busy,
  onActive,
  preferences,
  updatePreferences,
}: VoiceProps) {
  const localSpeech = useData<SpeechSettings>(speechState ? null : "/settings/speech");
  const speech = speechState ?? localSpeech;
  const [error, setError] = useState("");
  const [phase, setPhase] = useState<"idle" | "listening" | "opening" | "transcribing">("idle");
  const [trial, setTrial] = useState(false);
  const [preview, setPreview] = useState("");
  const [level, setLevel] = useState(0);
  const [seconds, setSeconds] = useState(0);
  const { autoRead, autoSubmit } = preferences;
  const autoVad = preferences.autoVad ?? speech.data?.auto_vad ?? true;
  const active = phase !== "idle";
  const { speaking, speak, stopPlayback } = useQuestionReader(
    target, question, speech.data, autoRead, lastRead, setError, busy || active,
  );
  const capture = useRef<{ finish?: () => void; release: () => void } | null>(null);
  const recording = phase === "listening";
  const useTrial = trial && !!speech.data?.trial_seconds;
  const openingLabel = !useTrial && speech.data?.qwen_dictation ? "准备听写…" : "请求权限…";

  useEffect(() => () => capture.current?.release(), []);
  useEffect(() => {
    if (!recording) return;
    const id = window.setInterval(() => setSeconds((t) => t + 1), 1000);
    return () => window.clearInterval(id);
  }, [recording]);

  function releaseRecording() {
    capture.current?.release();
    setPhase("idle");
    setPreview("");
    setLevel(0);
  }

  async function record() {
    if (!speech.data || capture.current || busy) return;
    stopPlayback();
    setError("");
    setSeconds(0);
    setPhase("opening");
    onActive(true);
    const controller = new AbortController();
    const { signal } = controller;
    capture.current = {
      release: () => {
        capture.current = null;
        controller.abort();
        onActive(false);
      },
    };
    let result;
    try {
      result = await captureVoice(speech.data, target, {
        signal,
        useTrial,
        autoVad,
        prepareReadAloud: autoRead && autoSubmit,
        onListening: (finish) => {
          if (signal.aborted || !capture.current) return;
          capture.current.finish = finish;
          setPhase("listening");
        },
        onFinishing: () => setPhase("transcribing"),
        onLevel: setLevel,
        onPreview: setPreview,
      });
    } catch (error) {
      if (!signal.aborted) {
        releaseRecording();
        if (useTrial) {
          setTrial(false);
          speech.reload();
        }
        setError(message(error));
      }
      return;
    }
    if (signal.aborted) return;
    releaseRecording();
    if (useTrial) {
      setTrial(false);
      speech.reload();
    }
    const text = result?.text?.trim();
    if (!text) {
      setError(result?.warning || "没有识别到语音，可以重试或直接输入。");
      return;
    }
    if (result.warning) setError(result.warning);
    const updated = [draft.trim(), text].filter(Boolean).join("\n");
    setDraft(updated);
    if (autoSubmit && !result.warning && updated.length <= 10000) submit(updated);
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
            onClick={() => (recording ? capture.current?.finish?.() : void record())}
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
                  ? openingLabel
                  : phase === "transcribing"
                    ? "识别中…"
                    : "开始录音"}
              </>
            )}
          </button>
          {active && (
            <button type="button" className={s.link} onClick={releaseRecording}>
              {recording ? "取消录音" : phase === "opening" ? "取消请求" : "取消识别"}
            </button>
          )}
          <button
            type="button"
            className={s.link}
            disabled={!speaking && (busy || active || !speech.data)}
            onClick={() => (speaking ? stopPlayback() : void speak())}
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
        <small>{useTrial ? "体验转写 · 每次最多 120 秒" : speechLabel(speech.data)}</small>
      </div>
      {!!speech.data?.trial_seconds && (
        <label className="row">
          <input type="checkbox" checked={trial} disabled={active || busy}
            onChange={event => setTrial(event.target.checked)} />
          使用体验额度，将本次录音发送至阿里云转写（剩余 {speech.data.trial_seconds} 秒）
        </label>
      )}
      {preview && (
        <p className="muted" style={{ overflowWrap: "anywhere" }}>
          实时字幕 · {preview}
        </p>
      )}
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
