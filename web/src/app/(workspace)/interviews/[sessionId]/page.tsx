"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { ArrowLeft, AudioLines, Check, CircleStop, MessageSquareText, Mic, Send, Square, Volume2, VolumeX } from "lucide-react";
import CircleBadge from "@/components/ui/CircleBadge";
import { apiRequest, apiStreamSse } from "@/lib/api";
import { formatClock, INTERVIEW_TYPE_LABELS, topicLabel } from "@/lib/format";
import type { InterviewSessionPayload, InterviewTurn, SpeechSettings } from "@/lib/types";
import { createMicMonitor, fetchTtsAudioBlob, transcribeAudioBlob, type MicMonitorHandle } from "@/lib/voice";

type RecognitionAlternative = { transcript: string };
type RecognitionResult = { 0: RecognitionAlternative; isFinal: boolean };
type RecognitionEvent = { resultIndex: number; results: ArrayLike<RecognitionResult> };
type Recognition = { lang: string; continuous: boolean; interimResults: boolean; onresult: ((event: RecognitionEvent) => void) | null; onerror: (() => void) | null; onend: (() => void) | null; start: () => void; stop: () => void };
type RecognitionWindow = Window & { SpeechRecognition?: new () => Recognition; webkitSpeechRecognition?: new () => Recognition };
const fallbackSpeech = (text: string, onEnd?: () => void) => { const utterance = new SpeechSynthesisUtterance(text); utterance.lang = "zh-CN"; utterance.onend = () => onEnd?.(); window.speechSynthesis.speak(utterance); };

export default function InterviewSessionPage() {
  const params = useParams<{ sessionId: string }>();
  const sessionId = params.sessionId;
  const router = useRouter();
  const [payload, setPayload] = useState<InterviewSessionPayload | null>(null);
  const [speech, setSpeech] = useState<SpeechSettings | null>(null);
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [streamText, setStreamText] = useState("");
  const [seconds, setSeconds] = useState(0);
  const [autoRead, setAutoRead] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [recording, setRecording] = useState(false);
  const [recordSeconds, setRecordSeconds] = useState(0);
  const [autoVad, setAutoVad] = useState(true);
  const [autoSubmit, setAutoSubmit] = useState(true);
  const [level, setLevel] = useState(0);
  const [retrying, setRetrying] = useState(false);
  const [retryAnswer, setRetryAnswer] = useState("");
  const [retryStarted, setRetryStarted] = useState(false);
  const [modeOverride, setModeOverride] = useState<"text" | "voice" | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const answerRef = useRef("");
  const chunksRef = useRef<BlobPart[]>([]);
  const monitorRef = useRef<MicMonitorHandle | null>(null);
  const recognitionRef = useRef<Recognition | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const audioUrlRef = useRef<string | null>(null);
  const submittingRef = useRef(false);

  const refresh = useCallback(async () => {
    const [next, speechConfig] = await Promise.all([
      apiRequest<InterviewSessionPayload>(`/interviews/sessions/${sessionId}`),
      apiRequest<SpeechSettings>("/settings/speech").catch(() => null),
    ]);
    setPayload(next); setSpeech(speechConfig); if (speechConfig) setAutoVad(speechConfig.auto_vad);
  }, [sessionId]);
  useEffect(() => { void refresh().catch((e) => setError(e instanceof Error ? e.message : "无法载入这场面试")); }, [refresh]);
  useEffect(() => { const timer = window.setInterval(() => setSeconds((n) => n + 1), 1000); return () => window.clearInterval(timer); }, []);
  useEffect(() => { if (!recording) return; const timer = window.setInterval(() => setRecordSeconds((n) => n + 1), 1000); return () => window.clearInterval(timer); }, [recording]);
  useEffect(() => () => { recognitionRef.current?.stop(); monitorRef.current?.stop(); if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current); }, []);

  const turns = payload?.turns ?? [];
  const current = turns.find((turn) => turn.id === payload?.current_turn_id) ?? turns.find((turn) => turn.status === "active") ?? turns.find((turn) => turn.status === "pending") ?? null;
  const done = payload?.session.status === "completed";
  const completedCount = turns.filter((turn) => turn.status === "completed" || turn.status === "skipped" || turn.score != null).length;
  const mode = modeOverride ?? (payload?.session.blueprint?.mode === "voice" ? "voice" : "text");
  const voiceProvider = speech?.asr_provider ?? "browser";
  const providerName: Record<string, string> = { browser: "浏览器语音", openai_compatible: "OpenAI ASR", dashscope: "DashScope", local_sensevoice: "本地 SenseVoice" };
  const currentIndex = Math.max(0, turns.findIndex((turn) => turn.id === current?.id));

  const speakQuestion = useCallback(async (text: string) => {
    if (!text) return;
    setSpeaking(true);
    try {
      if (speech?.tts_provider === "browser") throw new Error("使用浏览器朗读");
      const blob = await fetchTtsAudioBlob(text, { voice: speech?.tts_voice, rate: speech?.tts_rate });
      if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
      const url = URL.createObjectURL(blob); audioUrlRef.current = url;
      const audio = new Audio(url); audioRef.current = audio;
      audio.onended = () => setSpeaking(false); audio.onerror = () => { setSpeaking(false); fallbackSpeech(text); };
      await audio.play();
    } catch { fallbackSpeech(text, () => setSpeaking(false)); }
  }, [speech]);
  useEffect(() => { if (autoRead && mode === "voice" && current?.question_text) void speakQuestion(current.question_text); }, [autoRead, mode, current?.id, current?.question_text, speakQuestion]);
  const stopSpeaking = () => { audioRef.current?.pause(); window.speechSynthesis.cancel(); setSpeaking(false); };

  const submitAnswer = async (text = answer, turn = current) => {
    if (!turn || !text.trim() || submittingRef.current) return;
    submittingRef.current = true; setBusy(true); setError(""); setStreamText("");
    try {
      await apiStreamSse(`/interviews/sessions/${sessionId}/turns/${turn.id}/answer`, { answer_text: text.trim() }, (event) => {
        const data = event.data as { text?: string; content?: string; delta?: string; message?: string } | string;
        if (typeof data === "string") setStreamText((currentText) => currentText + data);
        else { const piece = data.delta ?? data.text ?? data.content ?? data.message; if (piece) setStreamText((currentText) => currentText + piece); }
      });
      answerRef.current = ""; setAnswer(""); setRetryAnswer(""); setRetryStarted(false); await refresh();
    } catch (e) { setError(e instanceof Error ? e.message : "提交回答失败"); }
    finally { setBusy(false); submittingRef.current = false; }
  };

  const stopRecording = async () => {
    recognitionRef.current?.stop(); recognitionRef.current = null;
    if (recorderRef.current?.state === "recording") recorderRef.current.stop();
    monitorRef.current?.stop(); monitorRef.current = null; setRecording(false); setLevel(0);
  };
  const startRecording = async () => {
    setError(""); setRecordSeconds(0);
    if (voiceProvider === "browser") {
      const SpeechRecognition = (window as RecognitionWindow).SpeechRecognition ?? (window as RecognitionWindow).webkitSpeechRecognition;
      if (!SpeechRecognition) { setError("当前浏览器不支持语音识别，请切换到文字回答或在设置中改用云端识别。"); return; }
      const recognition = new SpeechRecognition(); recognition.lang = "zh-CN"; recognition.continuous = true; recognition.interimResults = true;
      recognition.onresult = (event) => { let transcript = ""; for (let i = event.resultIndex; i < event.results.length; i += 1) transcript += event.results[i][0]?.transcript ?? ""; answerRef.current = `${answerRef.current.replace(/\s+$/, "")}${transcript}`; setAnswer(answerRef.current); };
      recognition.onerror = () => setError("浏览器语音识别暂时中断，请检查麦克风权限。");
      recognition.onend = () => { setRecording(false); recognitionRef.current = null; if (autoSubmit && answerRef.current.trim()) void submitAnswer(answerRef.current); };
      recognitionRef.current = recognition; recognition.start(); setRecording(true); return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const recorder = new MediaRecorder(stream); chunksRef.current = []; recorderRef.current = recorder;
      recorder.ondataavailable = (event) => { if (event.data.size) chunksRef.current.push(event.data); };
      recorder.onstop = async () => {
        const audioBlob = new Blob(chunksRef.current, { type: recorder.mimeType || "audio/webm" });
        try {
          setBusy(true);
          const result = await transcribeAudioBlob(audioBlob, { provider: voiceProvider, filename: "interview-answer.webm" });
          const combined = [answerRef.current.trim(), result.text.trim()].filter(Boolean).join("\n");
          answerRef.current = combined; setAnswer(combined);
          if (autoSubmit && result.text.trim()) await submitAnswer(combined);
        } catch (e) { setError(e instanceof Error ? e.message : "语音转写失败"); }
        finally { setBusy(false); }
      };
      monitorRef.current = createMicMonitor(stream, { enabled: autoVad, silenceMs: speech?.vad_silence_ms ?? 2000, onLevel: setLevel, onSilence: () => { if (autoVad) void stopRecording(); } });
      recorder.start(); setRecording(true);
    } catch (e) { setError(e instanceof Error ? e.message : "无法访问麦克风，请检查浏览器权限。"); }
  };

  const skipTurn = async () => { if (!current) return; setBusy(true); try { await apiRequest(`/interviews/sessions/${sessionId}/turns/${current.id}/skip`, { method: "POST" }); await refresh(); } catch (e) { setError(e instanceof Error ? e.message : "跳过失败"); } finally { setBusy(false); } };
  const finish = async () => { setBusy(true); try { await apiRequest(`/interviews/sessions/${sessionId}/finish`, { method: "POST" }); await refresh(); } catch (e) { setError(e instanceof Error ? e.message : "生成报告失败"); } finally { setBusy(false); } };
  const startRetry = async (turn: InterviewTurn) => { setRetrying(true); try { const result = await apiRequest<{ retry_question_text?: string } | InterviewTurn>(`/interviews/turns/${turn.id}/retry/start`, { method: "POST" }); const retry = (result as { retry_question_text?: string }).retry_question_text; if (retry) setPayload((old) => old ? { ...old, turns: old.turns.map((item) => item.id === turn.id ? { ...item, retry_question_text: retry } : item) } : old); setRetryStarted(true); } catch (e) { setError(e instanceof Error ? e.message : "暂时无法开始二刷"); } finally { setRetrying(false); } };
  const submitRetry = async (turn: InterviewTurn) => { if (!retryAnswer.trim()) return; setRetrying(true); try { await apiRequest(`/interviews/turns/${turn.id}/retry/submit`, { method: "POST", body: JSON.stringify({ answer_text: retryAnswer.trim() }) }); await refresh(); setRetryAnswer(""); setRetryStarted(false); } catch (e) { setError(e instanceof Error ? e.message : "二刷提交失败"); } finally { setRetrying(false); } };
  const turnResults = useMemo(() => turns.filter((turn) => turn.score != null), [turns]);

  if (!payload) return <main className="grid h-[calc(100vh-96px)] place-items-center rounded-2xl bg-slate-950 text-sm text-slate-300">正在进入模拟面试间…</main>;
  return <main className="flex h-[calc(100vh-96px)] flex-col overflow-hidden rounded-2xl bg-slate-950 text-slate-100 shadow-xl shadow-slate-900/10">
    <header className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-white/10 px-4 py-3 lg:px-6"><div className="flex items-center gap-3"><button onClick={() => router.push("/interviews")} className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-xs text-slate-300 hover:bg-white/10"><ArrowLeft size={15}/>退出面试间</button><span className="hidden h-5 w-px bg-white/15 sm:block"/><span className="text-sm font-semibold tracking-wide text-white">模拟面试间</span><span className="rounded-full bg-white/10 px-2.5 py-1 text-[11px] text-slate-300">{INTERVIEW_TYPE_LABELS[payload.session.interview_type] ?? "模拟面试"}</span></div><div className="flex items-center gap-2"><button onClick={() => setModeOverride(mode === "voice" ? "text" : "voice")} className="inline-flex items-center gap-1.5 rounded-full border border-white/15 px-3 py-1.5 text-xs text-slate-200 transition hover:bg-white/10">{mode === "voice" ? <AudioLines size={14}/> : <MessageSquareText size={14}/>} {mode === "voice" ? "语音模拟" : "文字练习"}</button><span className="rounded-full bg-white/5 px-3 py-1.5 font-mono text-xs tabular-nums text-slate-300">{formatClock(seconds)}</span></div></header>
    <div className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-[220px_minmax(0,1fr)]">
      <aside className="hidden min-h-0 flex-col border-r border-white/10 bg-white/[0.02] p-4 lg:flex"><div className="flex items-end justify-between"><div><p className="text-xs text-slate-400">答题进度</p><p className="mt-1 text-lg font-semibold text-white">{completedCount}<span className="mx-1 text-sm font-normal text-slate-500">/</span>{turns.length}</p></div><span className="text-xs text-slate-400">{formatClock(seconds)}</span></div><div className="mt-4 h-1.5 rounded-full bg-white/10"><div className="h-full rounded-full bg-teal-400 transition-all" style={{ width: `${turns.length ? completedCount / turns.length * 100 : 0}%` }}/></div><div className="mt-5 min-h-0 flex-1 space-y-2 overflow-y-auto">{turns.map((turn, index) => { const complete = turn.score != null || turn.status === "completed" || turn.status === "skipped"; return <div key={turn.id} className={`flex items-start gap-2.5 rounded-xl p-2.5 ${turn.id === current?.id ? "bg-white/10" : ""}`}><CircleBadge value={complete ? "✓" : index + 1} tone={complete ? "emerald" : turn.id === current?.id ? "teal" : "slate"} size="md" className={turn.id === current?.id ? "bg-teal-400 text-slate-950" : "!bg-white/10 !text-slate-300"}/><div className="min-w-0 pt-0.5"><p className={`truncate text-xs ${turn.id === current?.id ? "font-semibold text-white" : "text-slate-400"}`}>{topicLabel(turn.topic_key)}</p><p className="mt-1 text-[10px] text-slate-500">{complete ? turn.score != null ? `${turn.score} 分` : "已跳过" : `第 ${index + 1} 题`}</p></div></div>; })}</div><div className="mt-4 flex items-center gap-2 border-t border-white/10 pt-4 text-xs text-slate-400"><span className="h-2 w-2 animate-pulse rounded-full bg-teal-400"/>练习计时中</div></aside>

      <section className="flex min-h-0 flex-col overflow-y-auto p-4 lg:p-7">
        {error && <div role="alert" className="mb-4 rounded-xl border border-rose-400/30 bg-rose-400/10 px-4 py-2.5 text-sm text-rose-200">{error}</div>}
        {done ? <div className="mx-auto my-auto w-full max-w-2xl rounded-2xl border border-white/10 bg-white/[0.04] p-6 text-center lg:p-10"><div className="mx-auto grid h-14 w-14 place-items-center rounded-2xl bg-teal-400/15 text-teal-300"><Check size={26}/></div><p className="mt-4 text-sm text-slate-400">本场练习已完成</p><h1 className="mt-2 text-3xl font-semibold text-white">{payload.session.total_score ?? "—"}<span className="ml-1 text-base font-normal text-slate-400">分</span></h1><p className="mt-2 text-sm text-slate-300">{turnResults.length} 道题完成评分</p><div className="mt-6 flex flex-wrap justify-center gap-3"><button onClick={() => router.push(`/interviews/${sessionId}/report`)} className="rounded-xl bg-teal-400 px-4 py-2.5 text-sm font-semibold text-slate-950 hover:bg-teal-300">查看完整多维复盘报告</button><button onClick={() => router.push("/interviews")} className="rounded-xl border border-white/15 px-4 py-2.5 text-sm text-slate-200 hover:bg-white/10">回到练习主页</button></div>{turnResults.filter((turn) => turn.score != null && turn.score < 70).map((turn) => <div key={turn.id} className="mt-5 rounded-xl border border-amber-300/20 bg-amber-300/[0.06] p-4 text-left"><div className="flex items-center justify-between gap-3"><div><p className="text-xs text-amber-200">低分复测 · {topicLabel(turn.topic_key)}</p><p className="mt-1 text-sm font-medium text-slate-100">{turn.retry_question_text || turn.question_text}</p></div>{turn.retry_score != null && <span className="rounded-lg bg-white/10 px-2 py-1 text-xs text-amber-100">{turn.score} → {turn.retry_score} 分</span>}</div>{retryStarted && turn.retry_score == null ? <><textarea aria-label="二刷回答" className="mt-3 min-h-24 w-full rounded-lg border border-white/10 bg-slate-900 p-3 text-sm outline-none focus:border-teal-300" value={retryAnswer} onChange={(e) => setRetryAnswer(e.target.value)} placeholder="再试一次，补充依据与取舍…"/><button disabled={retrying || !retryAnswer.trim()} onClick={() => void submitRetry(turn)} className="mt-2 rounded-lg bg-teal-400 px-3 py-2 text-xs font-semibold text-slate-950 disabled:opacity-50">提交二刷回答</button></> : turn.retry_score == null ? <button disabled={retrying} onClick={() => void startRetry(turn)} className="mt-3 rounded-lg border border-amber-200/30 px-3 py-2 text-xs font-medium text-amber-100 hover:bg-amber-100/10">开始二刷</button> : <p className="mt-2 text-xs text-teal-200">{turn.retry_diff_summary || `提升 ${Math.max(0, turn.retry_score - (turn.score ?? 0))} 分`}</p>}</div>)}</div> : !current ? <div className="m-auto max-w-md rounded-2xl border border-white/10 p-6 text-center"><p className="text-slate-300">当前没有待作答题目</p><button disabled={busy} onClick={() => void finish()} className="mt-4 rounded-xl bg-teal-400 px-4 py-2.5 text-sm font-semibold text-slate-950">结束并生成报告</button></div> : <>
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3"><div><p className="text-xs font-medium text-teal-300">第 {currentIndex + 1} 题 <span className="mx-1 text-slate-600">/</span> 共 {turns.length} 题</p><p className="mt-1.5 text-xs text-slate-400">难度 L{current.difficulty_level}<span className="mx-2 text-slate-600">·</span>{topicLabel(current.topic_key)}</p></div>{mode === "voice" && <button onClick={() => setAutoRead((value) => !value)} className={`inline-flex items-center gap-2 rounded-full border px-3 py-2 text-xs ${autoRead ? "border-teal-300/30 bg-teal-300/10 text-teal-200" : "border-white/10 text-slate-300 hover:bg-white/5"}`}><span className={`h-1.5 w-1.5 rounded-full ${speaking ? "animate-pulse bg-teal-300" : autoRead ? "bg-teal-300" : "bg-slate-500"}`}/>{speaking ? "正在朗读题目" : "自动朗读题目"}{speaking && <span onClick={(e) => { e.stopPropagation(); stopSpeaking(); }} className="ml-1 underline">停止朗读</span>}</button>}</div>
          <h1 className="max-w-4xl text-lg font-semibold leading-relaxed text-white lg:text-xl">{current.question_text}</h1>
          {mode === "voice" && <div className="mt-5 rounded-xl border border-white/15 bg-white/5 p-3.5"><div className="flex flex-wrap items-center justify-between gap-3"><div className="flex items-center gap-2"><button disabled={busy} onClick={() => recording ? void stopRecording() : void startRecording()} className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-semibold ${recording ? "bg-rose-400 text-white" : "bg-teal-400 text-slate-950"}`}>{recording ? <CircleStop size={16}/> : <Mic size={16}/>} {recording ? "停止录音" : "开始语音回答"}</button><span className="font-mono text-xs tabular-nums text-slate-300">{formatClock(recordSeconds)}</span></div><div aria-label="麦克风音量" className="flex h-7 items-center gap-1">{[.35, .7, 1, .6, .42].map((height, index) => <span key={index} className="w-1 rounded-full bg-teal-300 transition-all" style={{ height: `${Math.max(18, height * (20 + level * 38))}%`, opacity: recording ? .45 + level * .55 : .35 }}/>)}</div></div><div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-white/10 pt-3 text-xs text-slate-300"><button onClick={() => { setAutoVad((value) => !value); monitorRef.current?.setEnabled(!autoVad); }} className="rounded-full border border-white/10 px-2.5 py-1 hover:bg-white/10">自动停顿结束：{autoVad ? "开" : "关"}</button><label className="inline-flex items-center gap-1.5"><input type="checkbox" checked={autoSubmit} onChange={(e) => setAutoSubmit(e.target.checked)} className="accent-teal-400"/>转写完成后自动提交</label><span className="ml-auto rounded-full bg-white/10 px-2.5 py-1">{providerName[voiceProvider]}</span><a href="/settings?tab=speech" className="text-teal-200 underline underline-offset-2">语音设置</a></div></div>}
          <label className="mt-5 block flex-1"><span className="sr-only">你的回答</span><textarea aria-label="你的回答" maxLength={10000} className="min-h-44 w-full resize-y rounded-xl border border-white/10 bg-white/[0.04] p-4 text-sm leading-7 text-slate-100 outline-none placeholder:text-slate-500 focus:border-teal-300/50 focus:ring-2 focus:ring-teal-300/10 lg:min-h-52" placeholder="先说结论，再展开思路、依据与结果…" value={answer} onChange={(e) => { answerRef.current = e.target.value; setAnswer(e.target.value); }} onKeyDown={(e) => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); void submitAnswer(); } }}/><span className="mt-1 block text-right text-[11px] text-slate-500">{answer.length}/10000 · Ctrl/Cmd + Enter 提交</span></label>
          {streamText && <p aria-live="polite" className="mt-2 rounded-lg bg-teal-300/5 px-3 py-2 text-xs leading-5 text-teal-100">{streamText}</p>}
          <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-white/10 pt-4"><div className="flex flex-wrap gap-2"><button onClick={() => void speakQuestion(current.question_text)} className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 px-3 py-2 text-xs text-slate-300 hover:bg-white/5">{speaking ? <VolumeX size={14}/> : <Volume2 size={14}/>}朗读当前问题</button><button disabled={busy} onClick={() => void skipTurn()} className="rounded-lg px-3 py-2 text-xs text-slate-400 hover:bg-white/5 hover:text-white">跳过本题</button></div><div className="flex flex-wrap gap-2"><button disabled={busy} onClick={() => void finish()} className="inline-flex items-center gap-1.5 rounded-lg border border-white/15 px-3 py-2 text-xs text-slate-200 hover:bg-white/5"><Square size={13}/>结束并生成报告</button><button disabled={busy || !answer.trim()} onClick={() => void submitAnswer()} className="inline-flex items-center gap-1.5 rounded-lg bg-teal-400 px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-teal-300 disabled:opacity-45">{busy ? <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-slate-950/30 border-t-slate-950"/> : <Send size={14}/>}提交回答</button></div></div>
        </>}
      </section>
    </div>
  </main>;
}
