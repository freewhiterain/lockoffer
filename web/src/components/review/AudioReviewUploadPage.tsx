"use client";

import React, { useEffect, useRef, useState, type ChangeEvent, type DragEvent } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight, Check, FileAudio2, LoaderCircle, Mic2, ShieldCheck, Upload, X } from "lucide-react";

import { apiRequest } from "@/lib/api";
import { loadAuthSession } from "@/lib/auth";
import {
  AUDIO_REVIEW_STAGES,
  type AudioReviewJobStatus,
  type AudioReviewUploadResponse,
  type ReviewApplicationOption,
  validateAudioFile,
} from "@/lib/reviews";

interface AudioReviewUploadPageProps {
  pollIntervalMs?: number;
}

interface ApplicationBoardResponse {
  columns?: Array<{ items?: ReviewApplicationOption[] }>;
}

type UploadPhase = "idle" | "uploading" | "processing" | "failed";

export default function AudioReviewUploadPage({ pollIntervalMs = 1200 }: AudioReviewUploadPageProps) {
  const router = useRouter();
  const [accessToken, setAccessToken] = useState<string | null>(null);
  const [applications, setApplications] = useState<ReviewApplicationOption[]>([]);
  const [applicationId, setApplicationId] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [phase, setPhase] = useState<UploadPhase>("idle");
  const [progress, setProgress] = useState(0);
  const [taskError, setTaskError] = useState<string | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const pollingRef = useRef<AbortController | null>(null);

  useEffect(() => {
    const session = loadAuthSession();
    if (!session) {
      router.replace("/login");
      return;
    }
    setAccessToken(session.access_token);
    void apiRequest<ApplicationBoardResponse>("/applications/board", { accessToken: session.access_token })
      .then((board) => {
        const items = (board.columns ?? []).flatMap((column) => column.items ?? []);
        setApplications(items.filter((item) => item.id && item.company && item.title));
      })
      .catch(() => setApplications([]));
  }, [router]);

  useEffect(() => {
    if (!file) {
      setPreviewUrl(null);
      return;
    }
    const url = URL.createObjectURL(file);
    setPreviewUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);

  useEffect(() => () => pollingRef.current?.abort(), []);

  function selectFile(candidate: File | undefined) {
    if (!candidate) return;
    const error = validateAudioFile(candidate);
    setFileError(error);
    setTaskError(null);
    if (error) {
      setFile(null);
      return;
    }
    setFile(candidate);
    setPhase("idle");
    setProgress(0);
  }

  function onFileChange(event: ChangeEvent<HTMLInputElement>) {
    selectFile(event.currentTarget.files?.[0]);
    event.currentTarget.value = "";
  }

  function onDrop(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault();
    setIsDragging(false);
    selectFile(event.dataTransfer.files?.[0]);
  }

  async function startUpload() {
    if (!file || !accessToken || phase === "uploading" || phase === "processing") return;
    const error = validateAudioFile(file);
    if (error) {
      setFileError(error);
      return;
    }
    pollingRef.current?.abort();
    const controller = new AbortController();
    pollingRef.current = controller;
    setFileError(null);
    setTaskError(null);
    setPhase("uploading");
    setProgress(0);

    try {
      const body = new FormData();
      body.append("file", file, file.name);
      if (applicationId) body.append("application_id", applicationId);
      const uploaded = await apiRequest<AudioReviewUploadResponse>("/reviews/upload-audio", {
        method: "POST",
        body,
        accessToken,
        signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      setPhase("processing");
      while (!controller.signal.aborted) {
        const job = await apiRequest<AudioReviewJobStatus>(`/jobs/${uploaded.job_id}`, {
          accessToken,
          signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        setProgress(Math.max(0, Math.min(100, job.progress ?? 0)));
        if (job.status === "completed") {
          router.push(`/interviews/${uploaded.session_id}/report`);
          return;
        }
        if (job.status === "failed") {
          setTaskError(job.error_message || "这段录音暂时无法生成复盘，请确认文件可正常播放后重试。");
          setPhase("failed");
          return;
        }
        await new Promise<void>((resolve) => window.setTimeout(resolve, Math.max(0, pollIntervalMs)));
      }
    } catch (error) {
      if (controller.signal.aborted) return;
      setTaskError(error instanceof Error ? error.message : "上传失败，请稍后重试。");
      setPhase("failed");
    }
  }

  const currentStage = AUDIO_REVIEW_STAGES.reduce((active, stage, index) => (
    progress >= stage.threshold ? index : active
  ), 0);

  return (
    <main className="review-upload-page">
      <header className="review-upload-heading">
        <div>
          <p className="review-eyebrow"><span /> REAL INTERVIEW REVIEW</p>
          <h1>把真实对话，变成下一次的底气。</h1>
          <p className="review-upload-intro">上传面试录音，LockOffer 会为你整理问答、表达表现与下一步值得补齐的考点。</p>
        </div>
        <div className="review-upload-trust"><ShieldCheck size={17} /><span>仅你本人可查看的私密复盘</span></div>
      </header>

      <div className="review-upload-layout">
        <section className="review-upload-card">
          <div className="review-section-heading">
            <span className="review-icon-tile"><Upload size={18} /></span>
            <div><p className="review-eyebrow">01 / ADD RECORDING</p><h2>添加面试录音</h2></div>
          </div>

          <label
            className={`review-dropzone${isDragging ? " is-dragging" : ""}${file ? " has-file" : ""}`}
            htmlFor="review-audio-file"
            onDragOver={(event) => { event.preventDefault(); setIsDragging(true); }}
            onDragLeave={() => setIsDragging(false)}
            onDrop={onDrop}
          >
            <input
              id="review-audio-file"
              aria-label="选择录音文件"
              type="file"
              accept=".mp3,.m4a,.wav,.ogg,.webm,audio/*"
              onChange={onFileChange}
            />
            <span className="review-dropzone-mark"><FileAudio2 size={24} /></span>
            <strong>{file ? file.name : "拖入录音文件，或点击选择"}</strong>
            <span className="review-dropzone-hint">支持 MP3、M4A、WAV、OGG、WEBM，单个文件不超过 150 MiB</span>
            {file && <span className="review-file-meta">{(file.size / 1024 / 1024).toFixed(file.size < 1024 * 1024 ? 2 : 1)} MiB · 已就绪</span>}
          </label>
          {fileError && <p className="review-inline-error" role="alert">{fileError}</p>}

          {file && previewUrl && (
            <div className="review-audio-preview">
              <div><Mic2 size={16} /><span>试听确认</span></div>
              <audio aria-label="录音预览" controls preload="metadata" src={previewUrl} />
              <button className="review-remove-file" type="button" aria-label="移除录音" onClick={() => { setFile(null); setTaskError(null); setPhase("idle"); }}><X size={16} /></button>
            </div>
          )}

          <label className="review-field-label" htmlFor="review-application">关联投递（可选）</label>
          <select
            id="review-application"
            aria-label="关联投递（可选）"
            value={applicationId}
            onChange={(event) => setApplicationId(event.target.value)}
          >
            <option value="">暂不关联投递</option>
            {applications.map((application) => <option key={application.id} value={application.id}>{application.company} · {application.title}</option>)}
          </select>

          {taskError && <p className="review-inline-error" role="alert">{taskError}</p>}
          <button
            className="review-submit-button"
            disabled={!file || !accessToken || phase === "uploading" || phase === "processing"}
            onClick={() => void startUpload()}
            type="button"
          >
            {phase === "uploading" ? <><LoaderCircle size={17} className="review-spinner" /> 正在安全上传</>
              : phase === "processing" ? <><LoaderCircle size={17} className="review-spinner" /> 正在整理录音</>
                : phase === "failed" ? <>重新上传 <ArrowRight size={16} /></>
                  : <>开始录音复盘 <ArrowRight size={16} /></>
            }
          </button>
          <p className="review-upload-footnote">上传即表示你有权处理这段录音。录音仅用于本次转写与复盘。</p>
        </section>

        <aside className="review-upload-side">
          <section className="review-process-card">
            <p className="review-eyebrow">A CLEARER NEXT STEP</p>
            <h2>从一段录音，到一份可行动的复盘</h2>
            <p>保留真实表达与原话证据，帮你找到值得带走的亮点和下一次可以练习的细节。</p>
            <ol className="review-process-list">
              <li><span>01</span><div><strong>听见回答</strong><small>整理对话与关键表达</small></div></li>
              <li><span>02</span><div><strong>看见表现</strong><small>回顾节奏、结构与考点</small></div></li>
              <li><span>03</span><div><strong>准备下一次</strong><small>保存面后待补考点</small></div></li>
            </ol>
          </section>

          {phase !== "idle" && (
            <section className="review-progress-card" aria-live="polite">
              <div className="review-progress-title"><span className="review-icon-tile"><Mic2 size={17} /></span><div><p className="review-eyebrow">YOUR REVIEW</p><h2>{phase === "failed" ? "复盘暂未完成" : phase === "uploading" ? "正在安全上传" : "正在生成复盘报告"}</h2></div></div>
              <div className="review-progress-track" role="progressbar" aria-label="录音复盘进度" aria-valuemin={0} aria-valuemax={100} aria-valuenow={progress}><span style={{ width: `${progress}%` }} /></div>
              <ol className="review-stage-list">
                {AUDIO_REVIEW_STAGES.map((stage, index) => {
                  const complete = phase !== "failed" && (index < currentStage || (progress >= 100 && index === currentStage));
                  const active = phase !== "failed" && index === currentStage && progress < 100;
                  return <li key={stage.label} className={complete ? "is-complete" : active ? "is-active" : ""}>
                    <span className="review-stage-check">{complete ? <Check size={13} /> : String(index + 1).padStart(2, "0")}</span><span>{stage.label}</span>{active && <LoaderCircle size={14} className="review-spinner" />}
                  </li>;
                })}
              </ol>
              {phase === "failed" && <p className="review-retry-hint">原录音会保留在页面中，确认可播放后可重新提交。</p>}
            </section>
          )}
        </aside>
      </div>
    </main>
  );
}
