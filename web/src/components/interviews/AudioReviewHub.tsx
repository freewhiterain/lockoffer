"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  ArrowUpRight,
  AudioLines,
  Check,
  ChevronRight,
  FileAudio2,
  History,
  Mic,
  RefreshCw,
  Square,
  Upload,
  X,
} from "lucide-react";
import { Loading, Notice } from "@/components/kit";
import { apiRequest } from "@/lib/api";
import { formatBytes, formatClock, formatShortDate } from "@/lib/format";
import type { ApplicationBoard, InterviewOverview } from "@/lib/types";
import { message, useData, useTask } from "./shared";
import TranscriptReview, { type ReviewJob } from "./TranscriptReview";
import s from "./practice.module.css";

type Review = InterviewOverview["sessions"][number] & { needs_confirmation?: boolean };
type Upload = ReviewJob & { confirmed?: boolean };
type Job = {
  status: "pending" | "running" | "completed" | "failed";
  progress: number;
  error_message?: string;
  result?: { session_id: string; needs_confirmation?: boolean };
};
const maxSize = 150 * 1024 * 1024;
const extensions = [".mp3", ".wav", ".m4a", ".ogg", ".webm"];

function HistoryList({
  current,
  editing,
  review,
}: {
  current?: string;
  editing: boolean;
  review: (id: string) => void;
}) {
  const { data, error, reload } = useData<{ items: Review[] }>("/interviews/sessions");
  const reviews = data?.items.filter((record) => record.session_kind === "real_audio_review") ?? [];
  const active = reviews.some((record) => record.status === "evaluating");
  useEffect(() => {
    if (!active) return;
    const timer = window.setTimeout(reload, 8000);
    return () => window.clearTimeout(timer);
  }, [active, data, reload]);
  return (
    <aside className="panel stack">
      <div className="between">
        <h2 className={s.headingIcon}>
          <History />
          录音记录
        </h2>
        <button className="icon-button" aria-label="刷新录音记录" onClick={reload}>
          <RefreshCw size={16} />
        </button>
      </div>
      {error ? (
        <Notice retry={reload}>{error}</Notice>
      ) : !data ? (
        <Loading />
      ) : !reviews.length ? (
        <p className="muted">
          第一份报告会出现在这里。你可以逐题核对原话，再标记面试实际考到的主题。
        </p>
      ) : (
        <div className={s.rows}>
          {reviews.map((record) => (
            <div className={s.lineItem} key={record.id}>
              <div>
                <strong>{formatShortDate(record.created_at)}</strong>
                <p className="muted">
                  {record.needs_confirmation ? (
                    <span className={s.warn}>待核对</span>
                  ) : record.status === "failed" ? (
                    <span className={s.warn}>处理失败</span>
                  ) : record.total_score != null ? "综合得分 " + record.total_score : "录音复盘"}
                </p>
              </div>
              {record.status === "completed" ? (
                <Link className={s.link} href={"/interviews/" + record.id + "/report"}>
                  {record.is_demo ? "示例报告" : "查看报告"}
                  <ChevronRight size={15} />
                </Link>
              ) : record.status === "failed" ? (
                record.needs_confirmation !== false && record.id !== current && (
                  <button
                    className={s.link}
                    disabled={editing}
                    title={editing ? "请先上传或移除当前录音" : undefined}
                    onClick={() => review(record.id)}
                  >
                    核对转写
                    <ChevronRight size={15} />
                  </button>
                )
              ) : (
                <span className="badge">整理中</span>
              )}
            </div>
          ))}
        </div>
      )}
    </aside>
  );
}

function Processing({
  upload,
  reset,
  complete,
  review,
}: {
  upload: Upload;
  reset: () => void;
  complete: () => void;
  review: (id: string) => void;
}) {
  const [job, setJob] = useState<Job>({ status: "pending", progress: 0 });
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  function retry() {
    setError("");
    setVersion((n) => n + 1);
  }
  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function check() {
      try {
        const status = await apiRequest<Job>("/jobs/" + upload.job_id, {
          signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        setJob(status);
        if (status.status === "failed" || status.status === "completed") complete();
        else timer = window.setTimeout(check, 1800);
      } catch (e) {
        if (!controller.signal.aborted) setError(message(e));
      }
    }
    void check();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [upload, version, complete]);
  const done = job.status === "completed";
  const failed = job.status === "failed";
  const needsReview = failed && job.result?.needs_confirmation;
  const phase =
    upload.confirmed
      ? job.progress < 88 ? "已确认转写，正在分析问答" : "汇总报告"
      : job.status === "pending"
      ? "已上传，正在排队"
      : job.progress < 45
        ? "转写录音"
        : job.progress < 70
          ? "整理问题与回答"
          : job.progress < 88
            ? "分析考点"
            : "汇总报告";
  return (
    <section className="panel stack">
      <div className="between">
        <h2 ref={heading} tabIndex={-1} className={s.headingIcon} aria-live="polite">
          {done ? <Check /> : <AudioLines />}
          {done ? "复盘报告已生成" : needsReview ? "转写待核对" : failed ? "录音未处理完成" : "正在整理录音"}
        </h2>
        {!done && !failed && (
          <button className="icon-button" aria-label="刷新处理进度" onClick={retry}>
            <RefreshCw size={16} />
          </button>
        )}
      </div>
      {error && <Notice retry={retry}>{error}</Notice>}
      {needsReview ? (
        <>
          <p className={s.callout} role="status">
            已保留转写原文。请标出面试官的提问和你的回答，无需重新上传录音。
          </p>
          <button className="button" onClick={() => review(upload.session_id)}>
            核对转写
            <ChevronRight size={16} />
          </button>
        </>
      ) : failed ? (
        <Notice>{job.error_message || "处理失败，请检查录音格式和语音服务后重试。"}</Notice>
      ) : done ? (
        <Link
          className="button"
          href={"/interviews/" + (job.result?.session_id || upload.session_id) + "/report"}
        >
          查看复盘报告
          <ArrowUpRight size={16} />
        </Link>
      ) : (
        <div className={s.callout} role="status">
          <div className="between">
            <strong>{phase}</strong>
            {job.progress}%
          </div>
          <progress aria-label="复盘处理进度" max={100} value={job.progress} />
          <p>可以先离开，稍后从录音记录查看报告。</p>
        </div>
      )}
      <button className="button secondary" onClick={reset}>
        {failed && !needsReview ? "重新选择录音" : "添加另一段录音"}
      </button>
    </section>
  );
}

function FilePreview({ file, clear, busy }: { file: File; clear: () => void; busy: boolean }) {
  const [src, setSrc] = useState("");
  useEffect(() => {
    if (!URL.createObjectURL) return;
    const url = URL.createObjectURL(file);
    setSrc(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);
  return (
    <div className={s.callout}>
      <div className="between">
        <div className={s.headingIcon}>
          <FileAudio2 />
          {file.name}
        </div>
        <button className="icon-button" disabled={busy} onClick={clear} aria-label="移除录音">
          <X size={17} />
        </button>
      </div>
      <small>{formatBytes(file.size)}</small>
      {src && <audio controls preload="metadata" src={src} aria-label="试听面试录音" />}
    </div>
  );
}

function Intake({
  onUpload,
  onEditing,
}: {
  onUpload: (upload: Upload) => void;
  onEditing: (active: boolean) => void;
}) {
  const board = useData<ApplicationBoard>("/applications/board");
  const [application, setApplication] = useState("");
  const [file, setFile] = useState<File>();
  const [drag, setDrag] = useState(false);
  const [error, setError] = useState("");
  const [phase, setPhase] = useState<"idle" | "opening" | "recording" | "closing">("idle");
  const [seconds, setSeconds] = useState(0);
  const task = useTask();
  const recorder = useRef<MediaRecorder | null>(null);
  const mounted = useRef(false);
  const recording = phase === "recording";
  useEffect(() => {
    onEditing(!!file || phase !== "idle");
  }, [file, phase, onEditing]);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      const current = recorder.current;
      if (current) {
        current.onstop = null;
        current.ondataavailable = null;
        if (current.state !== "inactive") current.stop();
        current.stream.getTracks().forEach((t) => t.stop());
      }
    };
  }, []);
  useEffect(() => {
    if (!recording) return;
    const start = Date.now();
    const id = window.setInterval(() => setSeconds(Math.floor((Date.now() - start) / 1000)), 1000);
    return () => window.clearInterval(id);
  }, [recording]);
  function choose(next?: File) {
    if (!next) return;
    setError("");
    if (!extensions.some((ext) => next.name.toLowerCase().endsWith(ext)))
      return setError("请使用 MP3、WAV、M4A、OGG 或 WEBM 音频。");
    if (!next.size) return setError("录音为空，请重新录制或选择其他文件。");
    if (next.size > maxSize) return setError("录音不能超过 150 MiB，请选择较小的文件。");
    setFile(next);
  }
  async function record() {
    setPhase("opening");
    setError("");
    setSeconds(0);
    let stream: MediaStream | undefined;
    try {
      if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder)
        throw new Error("当前设备无法录音，请直接上传音频文件。");
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!mounted.current) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      const current = new MediaRecorder(stream);
      const chunks: Blob[] = [];
      let size = 0;
      let failed = false;
      current.ondataavailable = (event) => {
        if (!event.data.size) return;
        chunks.push(event.data);
        size += event.data.size;
        if (size > maxSize && current.state === "recording") current.stop();
      };
      current.onerror = () => {
        failed = true;
        current.stream.getTracks().forEach((t) => t.stop());
      };
      current.onstop = () => {
        recorder.current = null;
        current.stream.getTracks().forEach((t) => t.stop());
        if (!mounted.current) return;
        setPhase("idle");
        if (failed) {
          setError("录音中断，请检查麦克风后重试。");
          return;
        }
        const type = current.mimeType || chunks[0]?.type || "audio/webm";
        const suffix = type.includes("mp4")
          ? "m4a"
          : type.includes("ogg")
            ? "ogg"
            : type.includes("wav")
              ? "wav"
              : "webm";
        choose(new File(chunks, "面试录音-" + Date.now() + "." + suffix, { type }));
      };
      current.start(1000);
      recorder.current = current;
      setPhase("recording");
    } catch (e) {
      stream?.getTracks().forEach((t) => t.stop());
      if (mounted.current) {
        setPhase("idle");
        setError(
          e instanceof DOMException ? "无法开始录音，请检查麦克风权限或选择文件。" : message(e),
        );
      }
    }
  }
  function stop() {
    if (recorder.current?.state !== "recording") return;
    setPhase("closing");
    recorder.current.stop();
  }
  function upload() {
    if (!file) return;
    void task.run(async () => {
      const form = new FormData();
      form.append("file", file);
      if (application) form.append("application_id", application);
      const result = await apiRequest<Upload>("/reviews/upload-audio", {
        method: "POST",
        body: form,
      });
      if (!result.job_id || !result.session_id)
        throw new Error("没有收到复盘任务编号，请刷新录音记录确认上传结果。");
      onUpload(result);
    });
  }
  return (
    <section className="panel stack">
      <h2>添加面试录音</h2>
      {file ? (
        <FilePreview
          file={file}
          busy={task.busy}
          clear={() => {
            task.clearError();
            setFile(undefined);
          }}
        />
      ) : phase === "idle" ? (
        <>
          <label
            className={s.file}
            data-dragging={drag}
            onDragOver={(e) => {
              e.preventDefault();
              setDrag(true);
            }}
            onDragLeave={() => setDrag(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDrag(false);
              choose(e.dataTransfer.files[0]);
            }}
          >
            <Upload size={25} />
            <strong>选择录音或拖放文件到这里</strong>
            <small className="muted">MP3、WAV、M4A、OGG 或 WEBM，最大 150 MiB</small>
            <input
              type="file"
              aria-label="选择录音"
              accept={extensions.join(",")}
              onChange={(e) => {
                choose(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
          </label>
          <button className="button secondary" onClick={record}>
            <Mic size={16} />
            使用麦克风录制
          </button>
        </>
      ) : (
        <div className={s.stage}>
          <h3 role="status">
            {recording
              ? "正在录制"
              : phase === "opening"
                ? "正在请求麦克风权限…"
                : "正在生成录音文件…"}
          </h3>
          <div className="between">
            <strong>{formatClock(seconds)}</strong>
            <button className="button secondary" disabled={!recording} onClick={stop}>
              <Square size={15} />
              结束录音
            </button>
          </div>
          <small>录制结束后可先试听，确认后再上传。</small>
        </div>
      )}
      {error && <Notice>{error}</Notice>}
      <label className="field">
        关联投递（可选）
        <select
          value={application}
          onChange={(e) => setApplication(e.target.value)}
          disabled={task.busy}
        >
          <option value="">不关联投递</option>
          {board.data?.columns
            .flatMap((column) => column.items)
            .map((item) => (
              <option key={item.id} value={item.id}>
                {item.company} · {item.title}
              </option>
            ))}
        </select>
      </label>
      {board.error && <Notice retry={board.reload}>{board.error}</Notice>}
      <p className="muted">
        录制或上传前，请确认已获参与者同意。开始复盘后会转写对话、分析问答，并将有效考点记入复习记录。
      </p>
      {file && task.error && <Notice>{task.error}</Notice>}
      {file && (
        <button className="button" disabled={task.busy} onClick={upload}>
          <AudioLines size={17} />
          {task.busy ? "正在上传…" : "开始复盘"}
        </button>
      )}
    </section>
  );
}

export default function AudioReviewHub() {
  const [upload, setUpload] = useState<Upload>();
  const [editing, setEditing] = useState(false);
  const [reviewId, setReviewId] = useState<string>();
  const [refresh, setRefresh] = useState(0);
  const complete = useCallback(() => setRefresh((n) => n + 1), []);
  function processReview(value: Upload) {
    setReviewId(undefined);
    setEditing(false);
    setUpload(value);
    complete();
  }
  if (reviewId) {
    return (
      <TranscriptReview
        sessionId={reviewId}
        onConfirm={(value) => processReview({ ...value, confirmed: true })}
        onBack={() => {
          setReviewId(undefined);
          if (upload?.session_id === reviewId) setUpload(undefined);
        }}
      />
    );
  }
  return (
    <div className={"page " + s.workspace}>
      <header className="heading">
        <div>
          <h1>录音复盘</h1>
          <p>从真实对话中找出追问、回答依据和可以重新练习的考点。</p>
        </div>
        <Link className="button secondary" href="/interviews">
          模拟面试
        </Link>
      </header>
      <div className="split">
        {upload ? (
          <Processing
            upload={upload}
            complete={complete}
            review={setReviewId}
            reset={() => setUpload(undefined)}
          />
        ) : (
          <Intake onUpload={processReview} onEditing={setEditing} />
        )}
        <HistoryList
          key={refresh}
          current={upload?.session_id}
          editing={editing}
          review={setReviewId}
        />
      </div>
    </div>
  );
}
