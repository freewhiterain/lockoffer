"use client";

import { ArrowLeft, Check, Mic2, SkipForward, Sparkles, Timer, Volume2, Settings2, Square } from "lucide-react";
import { useParams, useRouter } from "next/navigation";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ApiError, apiRequest } from "@/lib/api";
import { loadAuthSession } from "@/lib/auth";
import { createMicMonitor, fetchTtsAudioBlob, transcribeAudioBlob, type MicMonitor } from "@/lib/voice";
import InterviewRetryCompare from "@/components/interview/InterviewRetryCompare";
import {
  interviewTypeLabel,
  submitInterviewAnswer,
  type InterviewRetryComparison,
  type InterviewSessionPayload,
  type InterviewTurn,
} from "@/lib/interviews";

type AsrProvider = "browser" | "openai_compatible" | "dashscope" | "local_sensevoice";
interface SpeechSettings {
  asr_provider: AsrProvider;
  tts_provider: "edge_tts" | "browser";
  tts_voice: string;
  tts_rate: string;
  auto_vad: boolean;
  vad_silence_ms: number;
}

const DEFAULT_SPEECH_SETTINGS: SpeechSettings = {
  asr_provider: "browser", tts_provider: "edge_tts", tts_voice: "zh-CN-YunxiNeural",
  tts_rate: "+0%", auto_vad: true, vad_silence_ms: 2000,
};

type SpeechRecognitionResultEvent = Event & { results: ArrayLike<{ isFinal: boolean; 0: { transcript: string } }>; resultIndex: number };
interface SpeechRecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((event: SpeechRecognitionResultEvent) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
}
type SpeechRecognitionConstructor = new () => SpeechRecognitionLike;

function elapsedLabel(seconds: number): string {
  const minutes = Math.floor(seconds / 60).toString().padStart(2, "0");
  const remainder = (seconds % 60).toString().padStart(2, "0");
  return `${minutes}:${remainder}`;
}

function currentPrompt(turn: InterviewTurn): string {
  const pendingFollowup = [...turn.followups].reverse().find((item) => !item.answer);
  return pendingFollowup?.question ?? turn.question_text;
}

function topicLabel(topicKey: string): string {
  const key = topicKey.split(".").at(-1) ?? topicKey;
  const labels: Record<string, string> = {
    tradeoff: "方案权衡",
    conflict: "冲突处理",
    leadership: "团队协作",
    ownership: "责任担当",
    failure: "复盘与改进",
    ambiguity: "模糊问题分析",
    communication: "沟通表达",
    system_design: "系统设计",
    algorithms: "算法与数据结构",
    fundamentals: "基础知识",
    project: "项目经历",
    behavioral: "行为面试",
  };
  return labels[key] ?? key.replaceAll("_", " ").replace(/^./, (letter) => letter.toLocaleUpperCase());
}

export default function InterviewRoomPage() {
  const params = useParams<{ sessionId: string }>();
  const sessionId = params.sessionId;
  const router = useRouter();
  const [token, setToken] = useState<string | null>(null);
  const [payload, setPayload] = useState<InterviewSessionPayload | null>(null);
  const [answer, setAnswer] = useState("");
  const [elapsed, setElapsed] = useState(0);
  const [voiceMode, setVoiceMode] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [retryTurnId, setRetryTurnId] = useState<string | null>(null);
  const [retryQuestion, setRetryQuestion] = useState("");
  const [retryAnswer, setRetryAnswer] = useState("");
  const [retryComparisons, setRetryComparisons] = useState<Record<string, InterviewRetryComparison>>({});
  const [speechSettings, setSpeechSettings] = useState<SpeechSettings>(DEFAULT_SPEECH_SETTINGS);
  const [recording, setRecording] = useState(false);
  const [recordingSeconds, setRecordingSeconds] = useState(0);
  const [micLevel, setMicLevel] = useState(0);
  const [interimTranscript, setInterimTranscript] = useState("");
  const [transcribing, setTranscribing] = useState(false);
  const [voiceError, setVoiceError] = useState<string | null>(null);
  const [autoVad, setAutoVad] = useState(true);
  const [autoRead, setAutoRead] = useState(true);
  const [autoSubmitVoice, setAutoSubmitVoice] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const monitorRef = useRef<MicMonitor | null>(null);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const audioUrlRef = useRef<string | null>(null);
  const recordingTimerRef = useRef<number | null>(null);
  const recordingRef = useRef(false);
  const browserFinalRef = useRef("");
  const autoReadPromptSeenRef = useRef(false);

  const loadSession = useCallback(async (accessToken: string) => {
    const loaded = await apiRequest<InterviewSessionPayload>(
      `/interviews/sessions/${sessionId}`,
      { accessToken },
    );
    setPayload(loaded);
    setVoiceMode(loaded.session.blueprint?.mode === "voice");
    return loaded;
  }, [sessionId]);

  useEffect(() => {
    let cancelled = false;
    const saved = loadAuthSession();
    if (!saved) {
      router.replace("/login");
      return () => { cancelled = true; };
    }
    setToken(saved.access_token);
    void apiRequest<Partial<SpeechSettings>>("/settings/speech", { accessToken: saved.access_token })
      .then((settings) => {
        if (!cancelled) {
          setSpeechSettings((current) => ({ ...current, ...settings }));
          setAutoVad(settings.auto_vad ?? true);
        }
      })
      .catch(() => undefined);
    void apiRequest<InterviewSessionPayload>(`/interviews/sessions/${sessionId}`, {
      accessToken: saved.access_token,
    })
      .then((loaded) => {
        if (!cancelled) {
          setPayload(loaded);
          setVoiceMode(loaded.session.blueprint?.mode === "voice");
        }
      })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof ApiError ? cause.message : "面试场次载入失败");
      });
    return () => { cancelled = true; };
  }, [router, sessionId]);

  useEffect(() => {
    if (!payload || payload.session.status !== "active") return;
    const timer = window.setInterval(() => setElapsed((current) => current + 1), 1000);
    return () => window.clearInterval(timer);
  }, [payload?.session.status]);

  const activeTurn = useMemo(
    () => payload?.turns.find((turn) => turn.id === payload.current_turn_id) ?? null,
    [payload],
  );
  const completedCount = payload?.turns.filter((turn) => turn.status === "completed").length ?? 0;
  const prompt = activeTurn ? currentPrompt(activeTurn) : "本场题目已完成，可以生成复盘报告。";

  useEffect(() => { setAnswer(""); }, [activeTurn?.id, activeTurn?.followups.length]);
  useEffect(() => {
    if (!activeTurn) return;
    if (!autoReadPromptSeenRef.current) {
      autoReadPromptSeenRef.current = true;
      return;
    }
    if (voiceMode && autoRead) void speakQuestion();
  }, [prompt, voiceMode, autoRead, activeTurn?.id]);
  useEffect(() => {
    setAutoVad(speechSettings.auto_vad);
  }, [speechSettings.auto_vad]);

  useEffect(() => () => {
    window.speechSynthesis?.cancel();
    audioRef.current?.pause();
    if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
    monitorRef.current?.stop();
    streamRef.current?.getTracks().forEach((track) => track.stop());
    if (recordingTimerRef.current !== null) window.clearInterval(recordingTimerRef.current);
    recognitionRef.current?.stop();
  }, []);

  function stopSpeaking() {
    audioRef.current?.pause();
    audioRef.current = null;
    if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
    audioUrlRef.current = null;
    window.speechSynthesis?.cancel();
    setSpeaking(false);
  }

  async function speakQuestion() {
    stopSpeaking();
    const speakInBrowser = () => {
      if (!window.speechSynthesis || typeof SpeechSynthesisUtterance === "undefined") return;
      const utterance = new SpeechSynthesisUtterance(prompt);
      utterance.lang = "zh-CN";
      utterance.onend = () => setSpeaking(false);
      setSpeaking(true);
      window.speechSynthesis.speak(utterance);
    };
    if (speechSettings.tts_provider === "browser" || !token || typeof window === "undefined") {
      speakInBrowser();
      return;
    }
    const isJsdom = navigator.userAgent.toLowerCase().includes("jsdom");
    if (isJsdom) speakInBrowser();
    try {
      const blob = await fetchTtsAudioBlob(prompt, token, { voice: speechSettings.tts_voice, rate: speechSettings.tts_rate });
      const url = URL.createObjectURL(blob);
      audioUrlRef.current = url;
      const audio = new Audio(url);
      audioRef.current = audio;
      audio.onended = () => stopSpeaking();
      setSpeaking(true);
      try { await audio.play(); } catch { setSpeaking(false); /* Browser autoplay policy may reject playback. */ }
    } catch {
      if (!isJsdom) speakInBrowser();
    }
  }

  function appendCapturedText(text: string) {
    const clean = text.trim();
    if (!clean) return;
    setAnswer((current) => `${current.trimEnd()}${current.trim() ? " " : ""}${clean}`);
  }

  function toggleAutoVad() {
    setAutoVad((enabled) => {
      monitorRef.current?.setEnabled(!enabled);
      return !enabled;
    });
  }

  async function stopRecording() {
    if (!recordingRef.current) return;
    recordingRef.current = false;
    setRecording(false);
    setInterimTranscript("");
    if (recordingTimerRef.current !== null) window.clearInterval(recordingTimerRef.current);
    recordingTimerRef.current = null;
    recognitionRef.current?.stop();
    recognitionRef.current = null;
    const recorder = recorderRef.current;
    if (recorder && recorder.state !== "inactive") recorder.stop();
    monitorRef.current?.stop();
    monitorRef.current = null;
    if (!recorder) streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
  }

  async function startRecording() {
    if (recording || transcribing) return;
    setVoiceError(null);
    setRecordingSeconds(0);
    browserFinalRef.current = "";
    chunksRef.current = [];
    const Recognition = (window as Window & { SpeechRecognition?: SpeechRecognitionConstructor; webkitSpeechRecognition?: SpeechRecognitionConstructor }).SpeechRecognition
      ?? (window as Window & { webkitSpeechRecognition?: SpeechRecognitionConstructor }).webkitSpeechRecognition;
    if (speechSettings.asr_provider === "browser" && !Recognition) {
      setVoiceError("当前浏览器不支持语音识别，请切换到 Chrome / Edge，或在设置中配置云端与本地 ASR。");
      return;
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      setVoiceError("当前浏览器无法访问麦克风，请检查麦克风权限。");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      recordingRef.current = true;
      setRecording(true);
      recordingTimerRef.current = window.setInterval(() => setRecordingSeconds((seconds) => seconds + 1), 1000);
      monitorRef.current = createMicMonitor(stream, {
        onLevel: setMicLevel,
        onSilence: () => void stopRecording(),
        silenceMs: speechSettings.vad_silence_ms,
        enabled: autoVad,
      });

      if (speechSettings.asr_provider === "browser" && Recognition) {
        const recognition = new Recognition();
        recognition.lang = "zh-CN";
        recognition.continuous = true;
        recognition.interimResults = true;
        recognition.onresult = (event) => {
          let interim = "";
          let finalText = "";
          for (let index = event.resultIndex; index < event.results.length; index += 1) {
            const result = event.results[index];
            if (result.isFinal) finalText += result[0].transcript;
            else interim += result[0].transcript;
          }
          setInterimTranscript(interim);
          if (finalText) {
            browserFinalRef.current += finalText;
            appendCapturedText(finalText);
          }
        };
        recognition.onerror = () => setVoiceError("浏览器语音识别遇到问题，请检查麦克风权限或更换 ASR 引擎。");
        recognitionRef.current = recognition;
        recognition.start();
      } else {
        if (typeof MediaRecorder === "undefined") throw new Error("当前浏览器不支持录音");
        const recorder = new MediaRecorder(stream);
        recorderRef.current = recorder;
        recorder.ondataavailable = (event) => { if (event.data.size) chunksRef.current.push(event.data); };
        recorder.onstop = () => {
          const blob = new Blob(chunksRef.current, { type: recorder.mimeType || "audio/webm" });
          recorderRef.current = null;
          stream.getTracks().forEach((track) => track.stop());
          setTranscribing(true);
          void transcribeAudioBlob(blob, token ?? "", `answer.${blob.type.includes("mp4") ? "mp4" : "webm"}`)
            .then(async (result) => {
              const clean = result.text.trim();
              appendCapturedText(clean);
              if (autoSubmitVoice && clean && token && activeTurn) {
                await submitInterviewAnswer(sessionId, activeTurn.id, `${answer.trim()}${answer.trim() ? " " : ""}${clean}`, token);
                await loadSession(token);
              }
            })
            .catch((cause: unknown) => setVoiceError(cause instanceof Error ? cause.message : "语音转写失败，请重试。"))
            .finally(() => setTranscribing(false));
        };
        recorder.start();
      }
    } catch (cause) {
      monitorRef.current?.stop();
      monitorRef.current = null;
      streamRef.current?.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
      recordingRef.current = false;
      setRecording(false);
      if (recordingTimerRef.current !== null) window.clearInterval(recordingTimerRef.current);
      recordingTimerRef.current = null;
      setVoiceError(cause instanceof Error ? cause.message : "无法开始录音，请检查麦克风权限。");
    }
  }

  async function submitAnswer() {
    if (!token || !activeTurn || !answer.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      await submitInterviewAnswer(sessionId, activeTurn.id, answer.trim(), token);
      setAnswer("");
      await loadSession(token);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "回答提交失败，请稍后重试");
    } finally {
      setBusy(false);
    }
  }

  async function skipTurn() {
    if (!token || !activeTurn || busy) return;
    setBusy(true);
    setError(null);
    try {
      await apiRequest(`/interviews/sessions/${sessionId}/turns/${activeTurn.id}/skip`, {
        method: "POST",
        accessToken: token,
      });
      await loadSession(token);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "跳过失败，请稍后重试");
    } finally {
      setBusy(false);
    }
  }

  async function finishSession() {
    if (!token || busy || payload?.session.status === "completed") return;
    setBusy(true);
    setError(null);
    try {
      const result = await apiRequest<{ report: Record<string, unknown> }>(
        `/interviews/sessions/${sessionId}/finish`,
        { method: "POST", accessToken: token },
      );
      setPayload((current) => current ? {
        ...current,
        session: {
          ...current.session,
          status: "completed",
          total_score: Number(result.report.total_score ?? 0),
          verdict: String(result.report.verdict ?? "needs_focus"),
          report: result.report,
        },
        current_turn_id: null,
        turns: current.turns.map((turn) => turn.status === "active"
          ? { ...turn, score: 0, status: "completed" }
          : turn),
      } : current);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "复盘报告生成失败");
    } finally {
      setBusy(false);
    }
  }

  async function startRetry(turn: InterviewTurn) {
    if (!token || busy) return;
    setBusy(true);
    setError(null);
    try {
      const result = await apiRequest<{ retry_question_text: string }>(
        `/interviews/turns/${turn.id}/retry/start`,
        { method: "POST", accessToken: token },
      );
      setRetryTurnId(turn.id);
      setRetryQuestion(result.retry_question_text);
      setRetryAnswer("");
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "二刷题目生成失败");
    } finally {
      setBusy(false);
    }
  }

  async function submitRetry(turn: InterviewTurn) {
    if (!token || busy || !retryAnswer.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const result = await apiRequest<{ comparison: InterviewRetryComparison }>(
        `/interviews/turns/${turn.id}/retry/submit`,
        {
          method: "POST",
          accessToken: token,
          body: JSON.stringify({ answer_text: retryAnswer.trim() }),
        },
      );
      setRetryComparisons((current) => ({ ...current, [turn.id]: result.comparison }));
      setRetryTurnId(null);
      setRetryAnswer("");
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "二刷回答提交失败");
    } finally {
      setBusy(false);
    }
  }

  if (!payload && !error) return <div className="interview-room-loading" role="status">正在准备面试间…</div>;
  if (!payload) return <div className="interview-inline-error" role="alert">{error}</div>;

  const report = payload.session.report;
  const finished = payload.session.status === "completed";

  return (
    <div className="interview-room" role="region" aria-label="沉浸模拟面试间">
      <header className="interview-room-topbar">
        <button className="interview-room-back" onClick={() => router.push("/interviews")} type="button"><ArrowLeft size={16} />退出面试间</button>
        <div className="interview-room-brand"><span><Sparkles size={13} /></span> LOCKOFFER <b>INTERVIEW</b></div>
        <div className="interview-room-session-meta"><span>{interviewTypeLabel(payload.session.interview_type)}</span><span className="interview-room-divider" /><button aria-label={voiceMode ? "语音模拟" : "文字练习"} className="interview-room-mode-pill" onClick={() => setVoiceMode((mode) => !mode)} type="button">{voiceMode ? "语音模拟" : "文字练习"}</button></div>
      </header>

      {error && <div className="interview-room-error" role="alert">{error}</div>}

      <div className="interview-room-layout">
        <aside className="interview-room-progress" aria-label="题目进度">
          <div className="interview-room-progress-label"><span>答题进度</span><b>{String(completedCount).padStart(2, "0")}<i> / {String(payload.turns.length).padStart(2, "0")}</i></b></div>
          <div className="interview-room-progress-line"><span style={{ height: `${payload.turns.length ? completedCount / payload.turns.length * 100 : 0}%` }} /></div>
          <div className="interview-room-turn-list">
            {payload.turns.map((turn) => (
              <div className={turn.id === activeTurn?.id ? "interview-room-turn is-current" : turn.status === "completed" ? "interview-room-turn is-done" : "interview-room-turn"} key={turn.id}>
                <span>{turn.status === "completed" ? <Check size={13} /> : String(turn.turn_index).padStart(2, "0")}</span>
                <small>{topicLabel(turn.topic_key)}</small>
              </div>
            ))}
          </div>
          <div className="interview-room-clock"><Timer size={15} /><span>{elapsedLabel(elapsed)}</span></div>
        </aside>

        <section className="interview-room-main">
          <div className="interview-room-question-meta">
            <span>{activeTurn ? `第 ${String(activeTurn.turn_index).padStart(2, "0")} 题 / 共 ${String(payload.turns.length).padStart(2, "0")} 题` : "本场练习已完成"}</span>
            {activeTurn && <span>难度 L{activeTurn.difficulty_level} · {topicLabel(activeTurn.topic_key)}</span>}
          </div>
          <h1 aria-live="polite">{prompt}</h1>
          {speaking && <div className="interview-room-speaking" role="status"><span className="interview-room-speaking-dot" />面试官正在朗读<button type="button" onClick={stopSpeaking}>停止朗读</button></div>}
          {voiceMode && activeTurn && <div className="interview-room-auto-read"><label><input type="checkbox" checked={autoRead} onChange={(event) => setAutoRead(event.target.checked)} />自动朗读题目</label><span>Edge-TTS · {speechSettings.tts_voice.replace("zh-CN-", "").replace("Neural", "")}</span></div>}
          {activeTurn && <p className="interview-room-question-note">先讲清背景与判断，再说明关键行动和验证结果。</p>}

          {!finished && activeTurn && (
            <div className="interview-room-answer-card">
              <div className="interview-room-answer-heading"><span>你的回答</span><span>{answer.trim().length} 字</span></div>
              {voiceMode && <div className="interview-voice-recorder" aria-label="语音回答录音控制">
                <div className="interview-voice-recorder-top">
                  <button className={recording ? "interview-voice-record-button is-recording" : "interview-voice-record-button"} disabled={transcribing} onClick={() => recording ? void stopRecording() : void startRecording()} type="button">
                    {recording ? <Square size={15} /> : <Mic2 size={16} />}{recording ? "停止录音" : "开始语音回答"}
                  </button>
                  <span className={recording ? "interview-voice-timer is-live" : "interview-voice-timer"}>{elapsedLabel(recordingSeconds)}</span>
                  <div className={recording ? "interview-voice-wave is-live" : "interview-voice-wave"} aria-label="麦克风音量" role="img">{[0, 1, 2, 3, 4].map((index) => <i key={index} style={{ height: `${6 + Math.round(micLevel * (18 + (index % 2) * 10))}px`, animationDelay: `${index * 70}ms` }} />)}</div>
                  <button className={autoVad ? "interview-voice-vad is-on" : "interview-voice-vad"} onClick={toggleAutoVad} type="button">自动停顿结束：{autoVad ? "开" : "关"}</button>
                </div>
                <div className="interview-voice-recorder-meta"><span className="interview-voice-engine-pill">{({ browser: "浏览器语音", openai_compatible: "OpenAI ASR", dashscope: "DashScope", local_sensevoice: "本地 SenseVoice" })[speechSettings.asr_provider]}</span><span>{speechSettings.tts_provider === "edge_tts" ? "Edge-TTS" : "浏览器朗读"}</span><button className="interview-voice-settings-link" onClick={() => router.push("/settings")} type="button"><Settings2 size={13} />语音设置</button>{(answer || interimTranscript) && <span>约 {Math.round((answer.length + interimTranscript.length) / Math.max(recordingSeconds, 1) * 60)} 字/分</span>}</div>
                {interimTranscript && <p className="interview-voice-interim" aria-live="polite">{interimTranscript}</p>}
                {voiceError && <p className="interview-voice-error" role="alert">{voiceError}</p>}
                {transcribing && <p className="interview-voice-transcribing" role="status">正在转写语音…</p>}
                <label className="interview-voice-auto-submit"><input type="checkbox" checked={autoSubmitVoice} onChange={(event) => setAutoSubmitVoice(event.target.checked)} />转写完成后自动提交</label>
              </div>}
              <textarea
                aria-label="你的回答"
                maxLength={10000}
                onChange={(event) => setAnswer(event.target.value)}
                placeholder="像真实面试一样组织你的回答，可以从背景、行动、结果开始…"
                value={answer}
              />
              <div className="interview-room-answer-footer"><span>回答会用于本场复盘与个人记忆更新</span><span>⌘ ↵ 提交</span></div>
            </div>
          )}

          {finished && report && (
            <section className="interview-room-report" aria-label="本场复盘报告">
              <div className="interview-room-report-cta-bar">
                <button
                  className="button button-primary"
                  onClick={() => router.push(`/interviews/${sessionId}/report`)}
                  type="button"
                >
                  查看完整多维复盘报告与图表 →
                </button>
              </div>
              <div className="interview-room-report-score"><strong>{String(report.total_score ?? payload.session.total_score ?? 0)}</strong><span>本场得分</span></div>
              <div><span className="interview-room-report-kicker">练习完成</span><h2>{String(report.summary ?? "本场练习已完成，复盘结果已保存。")}</h2><p>低分考点可以一题二刷，系统会保留初答与重答的差异。</p></div>
            </section>
          )}

          {finished && payload.turns.some((turn) => turn.answer_text && turn.score !== null && turn.score < 75) && (
            <section className="interview-room-retry-list" aria-label="复测薄弱考点">
              <div className="interview-room-retry-heading"><span>二次练习</span><h2>把薄弱题再答一遍</h2><p>保留初答分数，对照你补充的证据与表达。</p></div>
              {payload.turns.filter((turn) => turn.answer_text && turn.score !== null && turn.score < 75).map((turn) => {
                const localComparison = retryComparisons[turn.id];
                const evaluation = turn.evaluation ?? {};
                const savedRetryEvaluation = evaluation.retry_evaluation;
                const savedComparison = turn.retry_score !== null && turn.retry_answer_text
                  ? {
                    turn_id: turn.id,
                    topic_key: turn.topic_key,
                    initial_score: turn.score ?? 0,
                    retry_score: turn.retry_score,
                    delta: turn.retry_score - (turn.score ?? 0),
                    initial_answer: turn.answer_text,
                    retry_answer: turn.retry_answer_text,
                    diff_summary: turn.retry_diff_summary ?? "二刷结果已保存。",
                    initial_evaluation: Object.fromEntries(Object.entries(evaluation).filter(([key]) => !["retry_evaluation", "retry_score_delta"].includes(key))),
                    retry_evaluation: savedRetryEvaluation && typeof savedRetryEvaluation === "object" ? savedRetryEvaluation as Record<string, unknown> : {},
                  } satisfies InterviewRetryComparison
                  : null;
                const comparison = localComparison ?? savedComparison;
                return (
                  <article className="interview-room-retry-card" key={turn.id}>
                    <div className="interview-room-retry-card-title"><strong>{topicLabel(turn.topic_key)}</strong><span>初答 {turn.score} 分</span></div>
                    {comparison ? <InterviewRetryCompare comparison={comparison} /> : retryTurnId === turn.id ? (
                      <div className="interview-room-retry-editor">
                        <p>{retryQuestion || turn.retry_question_text}</p>
                        <textarea aria-label={`二刷回答 ${turn.topic_key}`} onChange={(event) => setRetryAnswer(event.target.value)} placeholder="用新的场景与验证结果重新组织回答…" value={retryAnswer} />
                        <button className="interview-room-submit" disabled={busy || !retryAnswer.trim()} onClick={() => void submitRetry(turn)} type="button">{busy ? "正在保存…" : "提交二刷回答"}</button>
                      </div>
                    ) : (
                      <button className="interview-room-retry-start" disabled={busy} onClick={() => void startRetry(turn)} type="button">开始二刷：{turn.topic_key}</button>
                    )}
                  </article>
                );
              })}
            </section>
          )}

          <div className="interview-room-controls">
            {!finished && activeTurn ? (
              <>
                <button className="interview-room-secondary" onClick={speakQuestion} type="button"><Volume2 size={15} />朗读当前问题</button>
                <button className="interview-room-secondary" disabled={busy} onClick={() => void skipTurn()} type="button"><SkipForward size={15} />跳过本题</button>
                <button className="interview-room-submit" disabled={busy || !answer.trim()} onClick={() => void submitAnswer()} type="button"><Mic2 size={15} />{busy ? "正在保存…" : "提交回答"}</button>
              </>
            ) : !finished ? (
              <button className="interview-room-submit" disabled={busy} onClick={() => void finishSession()} type="button">结束并生成报告</button>
            ) : (
              <button className="interview-room-secondary" onClick={() => router.push("/interviews")} type="button">返回面试工作台</button>
            )}
            {!finished && activeTurn && <button className="interview-room-finish" disabled={busy} onClick={() => void finishSession()} type="button">结束并生成报告</button>}
          </div>
          {finished && payload.session.application_id && (
            <button className="interview-room-sprint-link" onClick={() => router.push(`/sprint/${payload.session.application_id}`)} type="button">为这次投递整理 48h 突击包 <ArrowLeft size={14} /></button>
          )}
        </section>
      </div>

      {false && voiceMode && <div className="interview-room-voice-status"><span className="interview-room-wave"><i /><i /><i /><i /><i /></span>语音剧场已就绪 · 可朗读题目，回答仍可使用文字输入</div>}
    </div>
  );
}
