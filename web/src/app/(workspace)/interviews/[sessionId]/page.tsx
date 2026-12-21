"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { ArrowLeft, Check, Mic, Send, SkipForward, TextCursorInput } from "lucide-react";
import { Dialog, Loading, Notice } from "@/components/kit";
import { post, useData, useTask } from "@/components/interviews/shared";
import s from "@/components/interviews/practice.module.css";
import VoiceAnswer, { type VoicePreferences } from "@/components/interviews/VoiceAnswer";
import { apiStreamSse, ApiError, type SseEvent } from "@/lib/api";
import { loadAuthSession } from "@/lib/auth";
import { useLeaveGuard } from "@/components/shell/useLeaveGuard";
import { confirmedProgress } from "@/lib/interviewProgress";
import { formatClock, INTERVIEW_TYPE_LABELS, topicLabel } from "@/lib/format";
import type { InterviewSessionPayload, SpeechSettings } from "@/lib/types";

function Elapsed() {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const started = Date.now();
    const timer = window.setInterval(
      () => setSeconds(Math.floor((Date.now() - started) / 1000)),
      1000,
    );
    return () => window.clearInterval(timer);
  }, []);
  return <small className="muted">本次作答 {formatClock(seconds)}</small>;
}

export default function InterviewSessionPage() {
  const { sessionId } = useParams<{ sessionId: string }>();
  const userId = loadAuthSession()?.user.id;
  return <InterviewSession key={JSON.stringify([userId, sessionId])} sessionId={sessionId} />;
}

function InterviewSession({ sessionId }: { sessionId: string }) {
  const path = "/interviews/sessions/" + sessionId;
  const router = useRouter();
  const { data, error, reload, replace } = useData<InterviewSessionPayload>(path);
  const [drafts, setDrafts] = useState<Record<string, { prompt: string; text: string }>>({});
  const [voice, setVoice] = useState<boolean>();
  const lastRead = useRef<string | null>(null);
  const [active, setActive] = useState(false);
  const [preferences, setPreferences] = useState<VoicePreferences>({
    autoRead: true,
    autoSubmit: false,
  });
  const [confirm, setConfirm] = useState<"finish" | "skip" | null>(null);
  const task = useTask();
  useLeaveGuard(
    active || Object.values(drafts).some((draft) => draft.text.trim()),
    active ? "语音录制仍在进行，确定离开面试？" : "还有未确认的回答，离开后将丢失当前草稿。确定离开？",
  );
  const voiceMode = voice ?? data?.session.blueprint?.mode === "voice";
  const speechState = useData<SpeechSettings>(
    voiceMode && data?.current_turn_id ? "/settings/speech" : null,
  );
  if (error) return <Notice retry={reload}>{error}</Notice>;
  if (!data) return <Loading />;
  const { session, turns, current_turn_id } = data;
  const current = turns.find((t) => t.id === current_turn_id);
  const step = current?.followups.length ?? 0;
  const key = current?.id + "." + step;
  const prompt = current?.followups.at(-1)?.question || current?.question_text || "";
  const answer = drafts[key]?.text ?? "";
  const previousDrafts = Object.entries(drafts).filter(([id]) => id !== key);
  function setAnswer(text: string) {
    setDrafts((previous) => {
      const next = { ...previous };
      if (text) next[key] = { prompt, text };
      else delete next[key];
      return next;
    });
  }
  const done = turns.filter((t) => t.status === "completed").length;
  const reportPath = "/interviews/" + sessionId + "/report";
  const disabled = task.busy || active;
  const complete = session.status === "completed";
  if (!complete && session.status !== "active")
    return (
      <div className={"page " + s.workspace}>
        <div className="panel stack">
          <h1>{session.status === "failed" ? "录音处理失败" : "正在整理录音"}</h1>
          <div className="row">
            <button className="button" onClick={reload}>
              刷新状态
            </button>
            <Link className={s.link} href="/reviews">
              返回录音复盘
            </Link>
          </div>
        </div>
      </div>
    );
  function reconcile(error: unknown): never {
    if (error instanceof ApiError && (error.status < 500 || error.code === 50303)) {
      if (error.status === 409) reload();
      throw error;
    }
    // The write may already have committed. Only read the authoritative snapshot.
    reload();
    throw new Error("未收到完整回复，已重新读取面试进度。请核对当前题目。");
  }
  const submit = (text: string) =>
    task.run(async () => {
      if (!current || !text.trim() || text.length > 10000) return;
      const events: SseEvent[] = [];
      try {
        await apiStreamSse(
          path + "/turns/" + current.id + "/answer",
          {
            answer_text: text.trim(),
            expected_followup_index: step,
            ...(voice !== undefined && { interaction_mode: voice ? "voice" : "text" }),
            ...(voiceMode && preferences.autoRead && { prepare_read_aloud: true }),
          },
          (event) => events.push(event),
        );
        if (events.at(-1)?.event !== "done") throw new Error("未收到提交确认");
        const progress = confirmedProgress(data, text.trim(), events);
        // A terminal event alone cannot confirm which answer was stored.
        if (progress) setAnswer("");
        if (voiceMode && progress) replace(progress);
        else reload();
      } catch (e) {
        reconcile(e);
      }
    });
  function finish() {
    return task.run(async () => {
      setConfirm(null);
      await post(path + "/finish").catch(reconcile);
      router.replace(reportPath);
    });
  }
  function skip() {
    return task.run(async () => {
      setConfirm(null);
      if (!current) return;
      await post(path + "/turns/" + current.id + "/skip", {
        expected_followup_index: step,
      }).catch(reconcile);
      setAnswer("");
      reload();
    });
  }
  return (
    <div className={"page " + s.workspace}>
      <header className="heading">
        <div className="stack">
          <Link className={s.link} href="/interviews">
            <ArrowLeft size={15} />
            返回面试
          </Link>
          <h1>{INTERVIEW_TYPE_LABELS[session.interview_type] ?? "面试练习"}</h1>
        </div>
        {current && !complete && (
          <button
            className="button secondary"
            disabled={disabled}
            onClick={() => setConfirm("finish")}
          >
            提前结束
          </button>
        )}
      </header>
      {task.error && (
        <Notice
          retry={
            disabled
              ? undefined
              : () => {
                  task.clearError();
                  reload();
                }
          }
        >
          {task.error}
        </Notice>
      )}
      {previousDrafts.length > 0 && (
        <details className="panel stack">
          <summary>{previousDrafts.length === 1 ? "查看上一轮草稿" : "查看之前的草稿"}</summary>
          {previousDrafts.map(([id, draft]) => (
            <div key={id}>
              <p className="muted">{draft.prompt}</p>
              <p className={s.answer}>{draft.text}</p>
            </div>
          ))}
        </details>
      )}
      <div className="split">
        {current && !complete ? (
          <section className="stack">
            <div className={voiceMode ? s.stage : "panel stack"}>
              <div className="between">
                <span className={s.stamp}>
                  第 {current.turn_index} / {turns.length} 题 {step > 0 ? "· 追问 " + step : ""}
                </span>
                <button className={s.link} disabled={disabled} onClick={() => setVoice(!voiceMode)}>
                  {voiceMode ? (
                    <>
                      <TextCursorInput size={16} />
                      切换文字
                    </>
                  ) : (
                    <>
                      <Mic size={16} />
                      切换语音
                    </>
                  )}
                </button>
              </div>
              <h2 className={s.prompt} aria-live="polite">
                {prompt}
              </h2>
              {step > 0 && (
                <details>
                  <summary>回看主问题和已提交回答</summary>
                  <p>{current.question_text}</p>
                  {current.followups.slice(0, -1).map((f, i) => (
                    <p key={i}>
                      追问 {i + 1} · {f.question}
                    </p>
                  ))}
                  <p className={s.answer}>{current.answer_text}</p>
                </details>
              )}
              {voiceMode && (
                <VoiceAnswer
                  speechState={speechState}
                  target={{ sessionId, turnId: current.id, step }}
                  lastRead={lastRead}
                  preferences={preferences}
                  updatePreferences={setPreferences}
                  key={key}
                  question={prompt}
                  draft={answer}
                  setDraft={setAnswer}
                  submit={submit}
                  busy={task.busy}
                  onActive={setActive}
                />
              )}
            </div>
            <form
              className="panel stack"
              onSubmit={(e) => {
                e.preventDefault();
                void submit(answer);
              }}
            >
              <label className="field">
                <span className="between">
                  你的回答<small className="muted">{answer.length} / 10000</small>
                </span>
                <textarea
                  aria-label="你的回答"
                  rows={8}
                  value={answer}
                  maxLength={10000}
                  required
                  disabled={disabled}
                  onChange={(e) => setAnswer(e.target.value)}
                  placeholder={
                    voiceMode
                      ? "录音结束后可以在这里核对文字，也可以直接输入。"
                      : "先给出判断，再解释理由和验证方式。"
                  }
                  onKeyDown={(e) => {
                    if (
                      (e.ctrlKey || e.metaKey) &&
                      e.key === "Enter" &&
                      !e.nativeEvent.isComposing
                    ) {
                      e.preventDefault();
                      e.currentTarget.form?.requestSubmit();
                    }
                  }}
                />
              </label>
              {answer.length > 10000 && <Notice>转写内容超过 10000 字，请精简后提交。</Notice>}
              <div className="between">
                <button
                  type="button"
                  className="button ghost"
                  disabled={disabled}
                  onClick={() => setConfirm("skip")}
                >
                  <SkipForward size={16} />
                  跳过本题
                </button>
                <button
                  className="button"
                  disabled={disabled || !answer.trim() || answer.length > 10000}
                >
                  <Send size={16} />
                  {task.busy ? "正在提交…" : "提交回答"}
                </button>
              </div>
            </form>
          </section>
        ) : (
          <section className="panel stack">
            <h2>{complete ? "面试已完成" : "所有题目已作答"}</h2>
            {complete ? (
              <Link className="button" href={reportPath}>
                查看面试报告
              </Link>
            ) : (
              <button className="button" disabled={disabled} onClick={finish}>
                {task.busy ? "正在生成…" : "结束面试并生成报告"}
              </button>
            )}
          </section>
        )}
        <aside className="panel stack">
          <div className="between">
            <h2>本场进度</h2>
            <span className="badge">
              {done} / {turns.length}
            </span>
          </div>
          {!complete && current && <Elapsed key={key} />}
          <progress aria-label="作答进度" max={turns.length || 1} value={done} />
          <div className={s.rows}>
            {turns.map((t) => (
              <div key={t.id} className={s.lineItem}>
                <div className="row">
                  <span className={s.number}>{String(t.turn_index).padStart(2, "0")}</span>
                  {topicLabel(
                    t.topic_key,
                    session.blueprint?.slots?.[t.turn_index - 1]?.topic_label,
                  )}
                </div>
                {t.id === current_turn_id ? (
                  <span className="badge">作答中</span>
                ) : t.evaluation?.skipped ? (
                  <span className="muted">已跳过</span>
                ) : t.status === "completed" ? (
                  <Check size={18} aria-label="已作答" />
                ) : (
                  <span className="muted">待答</span>
                )}
              </div>
            ))}
          </div>
          {!complete && (
            <p className="muted">
              每道主问题最多追问两次。离开后可继续练习，未提交的草稿不会保留。
            </p>
          )}
        </aside>
      </div>
      {confirm && (
        <Dialog
          title={confirm === "finish" ? "提前结束面试？" : "跳过这道题？"}
          onClose={() => setConfirm(null)}
        >
          <div className="stack">
            <p>
              {confirm === "finish"
                ? "未完成的题目都会记为跳过，本场将直接生成报告。"
                : "这道题将记为跳过，不能再回来提交答案。"}
            </p>
            <div className="row">
              <button className="button secondary" onClick={() => setConfirm(null)}>
                继续作答
              </button>
              <button className="button danger" onClick={confirm === "finish" ? finish : skip}>
                {confirm === "finish" ? "确认结束" : "确认跳过"}
              </button>
            </div>
          </div>
        </Dialog>
      )}
    </div>
  );
}
