"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight, AudioLines, Check, FileAudio2, FileUp, LoaderCircle, Mic, RefreshCw } from "lucide-react";
import AppSelect from "@/components/ui/AppSelect";
import CircleBadge from "@/components/ui/CircleBadge";
import { apiRequest } from "@/lib/api";
import { formatBytes, formatShortDate, INTERVIEW_TYPE_LABELS } from "@/lib/format";
import type { ApplicationBoard } from "@/lib/types";

type JobStatus = { id?: string; status?: string; stage?: string; current_step?: string; progress?: number; session_id?: string; result?: { session_id?: string }; error?: string; message?: string };
type ReviewItem = { id: string; status: string; interview_type: string; total_score: number | null; created_at: string | null; session_kind?: string; session_id?: string };
const maxBytes = 150 * 1024 * 1024;
const accepted = [".mp3", ".m4a", ".wav", ".ogg", ".webm"];
const steps = ["转写音频", "分析问答与考点", "写入长期记忆"];
const card = "rounded-2xl border border-slate-200 bg-white p-5 shadow-sm";

export default function AudioReviewHub() {
  const router = useRouter();
  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [board, setBoard] = useState<ApplicationBoard | null>(null);
  const [applicationId, setApplicationId] = useState("");
  const [reviews, setReviews] = useState<ReviewItem[]>([]);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [jobId, setJobId] = useState("");
  const [job, setJob] = useState<JobStatus | null>(null);
  const [error, setError] = useState("");
  const [recording, setRecording] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [recorder, setRecorder] = useState<MediaRecorder | null>(null);
  const chunks = useRef<BlobPart[]>([]);
  const applications = useMemo(() => board?.columns.flatMap((column) => column.items) ?? [], [board]);

  useEffect(() => {
    let active = true;
    Promise.all([apiRequest<ApplicationBoard>("/applications/board"), apiRequest<ReviewItem[] | { items?: ReviewItem[]; sessions?: ReviewItem[] }>("/interviews/sessions")])
      .then(([apps, response]) => { if (active) { const sessions = Array.isArray(response) ? response : response.items ?? response.sessions ?? []; setBoard(apps); setReviews(sessions.filter((session) => session.session_kind === "real" || session.session_kind === "audio_review").slice(0, 5)); } })
      .catch(() => undefined);
    return () => { active = false; };
  }, []);
  useEffect(() => { if (!recording) return; const timer = window.setInterval(() => setSeconds((value) => value + 1), 1000); return () => window.clearInterval(timer); }, [recording]);
  useEffect(() => {
    if (!jobId) return;
    let active = true;
    const poll = async () => {
      try { const status = await apiRequest<JobStatus>(`/jobs/${jobId}`); if (!active) return; setJob(status); if (!["completed", "failed", "error"].includes(status.status ?? "")) window.setTimeout(poll, 1800); }
      catch (e) { if (active) setError(e instanceof Error ? e.message : "获取复盘进度失败"); }
    };
    void poll(); return () => { active = false; };
  }, [jobId]);
  useEffect(() => () => { recorder?.stream.getTracks().forEach((track) => track.stop()); }, [recorder]);

  const validateFile = (candidate: File | undefined) => {
    setError("");
    if (!candidate) return;
    if (!accepted.some((ext) => candidate.name.toLowerCase().endsWith(ext))) { setError("请上传 MP3、M4A、WAV、OGG 或 WEBM 音频。"); return; }
    if (candidate.size > maxBytes) { setError("音频文件不能超过 150 MiB。"); return; }
    setFile(candidate); setJob(null); setJobId("");
  };
  const upload = async (recordedFile?: File) => {
    const source = recordedFile ?? file;
    if (!source) { setError("请先选择一段面试录音。"); return; }
    const form = new FormData(); form.append("file", source); if (applicationId) form.append("application_id", applicationId);
    setUploading(true); setError(""); setJob(null);
    try { const result = await apiRequest<{ job_id?: string; id?: string; status?: string }>("/reviews/upload-audio", { method: "POST", body: form }); const id = result.job_id ?? result.id; if (!id) throw new Error("上传成功，但没有收到处理任务编号"); setJobId(id); setJob({ status: result.status ?? "queued" }); setFile(null); }
    catch (e) { setError(e instanceof Error ? e.message : "录音上传失败"); }
    finally { setUploading(false); }
  };
  const startRecording = async () => {
    try { const stream = await navigator.mediaDevices.getUserMedia({ audio: true }); const next = new MediaRecorder(stream); chunks.current = []; next.ondataavailable = (event) => { if (event.data.size) chunks.current.push(event.data); }; next.onstop = () => { const blob = new Blob(chunks.current, { type: next.mimeType || "audio/webm" }); const audioFile = new File([blob], `面试录音-${Date.now()}.webm`, { type: blob.type }); setRecording(false); setRecorder(null); void upload(audioFile); }; next.start(); setRecorder(next); setSeconds(0); setRecording(true); setError(""); }
    catch (e) { setError(e instanceof Error ? e.message : "无法访问麦克风，请检查浏览器权限。"); }
  };
  const finishRecording = () => recorder?.state === "recording" && recorder.stop();
  const activeStep = (() => { const value = job?.current_step ?? job?.stage ?? ""; const matched = steps.findIndex((step) => value.includes(step)); if (matched >= 0) return matched; const progress = job?.progress; return typeof progress === "number" ? Math.min(2, Math.floor(progress > 1 ? progress / 34 : progress * 3)) : 0; })();
  const sessionId = job?.session_id ?? job?.result?.session_id;
  const completed = job?.status === "completed";

  return <main className="space-y-5 pb-8 text-slate-800"><header><p className="text-sm font-medium text-teal-700">让真实表现成为下一次的准备</p><h1 className="mt-1 text-2xl font-semibold tracking-tight text-[#0f3d3e]">录音复盘</h1><p className="mt-1 text-sm text-slate-500">上传或现场录制面试音频，自动整理问答、考点与长期记忆。</p></header>
    {error && <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{error}</div>}
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1.35fr)_minmax(300px,.8fr)]">
      <section className={card}><div className="flex items-start justify-between gap-3"><div><h2 className="font-semibold text-slate-900">添加面试录音</h2><p className="mt-1 text-xs text-slate-500">支持 MP3、M4A、WAV、OGG、WEBM，单个文件不超过 150 MiB</p></div><span className="grid h-10 w-10 place-items-center rounded-xl bg-teal-50 text-teal-800"><AudioLines size={19}/></span></div>
        <div onDragEnter={(e) => { e.preventDefault(); setDragging(true); }} onDragOver={(e) => e.preventDefault()} onDragLeave={(e) => { if (e.currentTarget === e.target) setDragging(false); }} onDrop={(e) => { e.preventDefault(); setDragging(false); validateFile(e.dataTransfer.files[0]); }} className={`mt-5 rounded-2xl border border-dashed p-7 text-center transition ${dragging ? "border-teal-500 bg-teal-50" : "border-slate-300 bg-slate-50/80"}`}><span className="mx-auto grid h-12 w-12 place-items-center rounded-2xl bg-white text-teal-700 shadow-sm"><FileUp size={21}/></span><p className="mt-3 text-sm font-semibold text-slate-800">拖放录音文件到这里</p><p className="mt-1 text-xs text-slate-500">也可以从设备中选择音频</p><input ref={inputRef} type="file" accept={accepted.join(",")} className="hidden" onChange={(e) => validateFile(e.target.files?.[0])}/><button onClick={() => inputRef.current?.click()} className="mt-4 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:border-teal-300 hover:text-teal-800">选择录音</button></div>
        {file && <div className="mt-3 flex items-center gap-3 rounded-xl border border-teal-100 bg-teal-50/60 p-3"><FileAudio2 className="text-teal-800" size={18}/><span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium text-slate-800">{file.name}</span><span className="text-xs text-slate-500">{formatBytes(file.size)}</span></span><button onClick={() => void upload()} disabled={uploading} className="rounded-lg bg-[#0f3d3e] px-3 py-2 text-xs font-semibold text-white disabled:opacity-60">{uploading ? "上传中…" : "开始复盘"}</button></div>}
        <div className="mt-4 grid gap-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end"><label className="space-y-1.5 text-xs font-medium text-slate-600"><span>关联投递（可选）</span><AppSelect value={applicationId} onChange={setApplicationId} ariaLabel="关联投递" placeholder="不关联投递" options={[{ value: "", label: "不关联投递" }, ...applications.map((application) => ({ value: application.id, label: `${application.company} · ${application.title}` }))]}/></label><button onClick={() => recording ? finishRecording() : void startRecording()} className={`inline-flex h-10 items-center justify-center gap-2 rounded-xl px-4 text-sm font-semibold ${recording ? "bg-rose-600 text-white" : "border border-teal-200 bg-teal-50 text-teal-900 hover:bg-teal-100"}`}><Mic size={16}/>{recording ? `结束录音 ${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}` : "开始录音复盘"}</button></div>
        {job && <div className="mt-5 rounded-xl border border-slate-200 bg-slate-50 p-4"><div className="flex items-center justify-between gap-3"><div className="flex items-center gap-2">{completed ? <Check className="text-teal-700" size={17}/> : <LoaderCircle className="animate-spin text-teal-700" size={17}/>}<p className="text-sm font-semibold text-slate-800">{completed ? "复盘处理完成" : job.status === "failed" || job.status === "error" ? "处理未完成" : "正在整理录音"}</p></div><button onClick={() => setJobId((value) => value)} className="rounded-lg p-1.5 text-slate-400 hover:bg-white"><RefreshCw size={14}/></button></div><div className="mt-4 grid grid-cols-3 gap-2">{steps.map((step, index) => <div key={step}><div className={`h-1.5 rounded-full ${completed || activeStep >= index ? "bg-teal-600" : "bg-slate-200"}`}/><p className={`mt-2 text-[10px] leading-4 ${completed || activeStep === index ? "font-medium text-teal-900" : "text-slate-400"}`}>{step}</p></div>)}</div>{(job.error || job.message) && <p className="mt-2 text-xs text-rose-700">{job.error || job.message}</p>}{sessionId && <button onClick={() => router.push(`/interviews/${sessionId}/report`)} className="mt-3 inline-flex items-center gap-1.5 rounded-lg bg-[#0f3d3e] px-3 py-2 text-xs font-semibold text-white">查看复盘报告<ArrowRight size={14}/></button>}</div>}
      </section>
      <aside className="rounded-2xl border border-[#0f3d3e] bg-[#0f3d3e] p-5 text-white shadow-sm"><p className="text-xs font-medium text-teal-200">复盘会帮你完成</p><h2 className="mt-1 text-lg font-semibold">从录音中提炼下一步</h2><div className="mt-5 space-y-4">{[[1, "听见回答", "识别对话内容，整理问题与回答脉络。"], [2, "看见表现", "回看表达节奏、回答结构与关键考点。"], [3, "准备下一次", "将有效证据沉淀为长期记忆，辅助后续练习。"]].map(([number, title, description]) => <div key={number} className="flex items-start gap-3"><CircleBadge value={number as number} tone="teal" size="md" className="!bg-white/15 !text-teal-100"/><div><p className="text-sm font-semibold">{title}</p><p className="mt-1 text-xs leading-5 text-teal-100/75">{description}</p></div></div>)}</div><div className="mt-6 rounded-xl border border-white/10 bg-white/5 p-3 text-xs leading-5 text-teal-100/80">录音只用于整理你的面试经历。关联投递后，报告也会显示在对应岗位的练习记录中。</div></aside>
    </div>
    <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm"><div className="flex items-center justify-between border-b border-slate-100 px-5 py-4"><div><h2 className="font-semibold text-slate-900">最近的真实面试复盘</h2><p className="mt-1 text-xs text-slate-500">继续查看已整理的录音报告</p></div><span className="text-xs text-slate-400">{reviews.length} 条记录</span></div>{reviews.length ? <div className="divide-y divide-slate-100">{reviews.map((review) => <button key={review.id} onClick={() => router.push(`/interviews/${review.session_id ?? review.id}/report`)} className="flex w-full items-center gap-3 px-5 py-3.5 text-left hover:bg-slate-50"><span className="grid h-9 w-9 place-items-center rounded-full bg-teal-50 text-teal-800"><AudioLines size={16}/></span><span className="min-w-0 flex-1"><span className="block text-sm font-medium">{INTERVIEW_TYPE_LABELS[review.interview_type] ?? "真实面试"}</span><span className="mt-1 block text-xs text-slate-400">{formatShortDate(review.created_at)}</span></span>{review.total_score != null ? <span className="text-sm font-semibold text-teal-800">{review.total_score} 分</span> : <span className="rounded-full bg-amber-50 px-2.5 py-1 text-xs text-amber-800">已复盘</span>}<ArrowRight size={15} className="text-slate-300"/></button>)}</div> : <div className="px-5 py-8 text-center text-sm text-slate-400">完成一次录音复盘后，报告会出现在这里。</div>}</section>
  </main>;
}
