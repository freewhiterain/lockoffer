"use client";

import React, { Suspense, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import {
  ArrowUpRight,
  CalendarDays,
  ChevronRight,
  Headphones,
  History,
  ListChecks,
  Mic,
  Play,
  TextCursorInput,
  X,
} from "lucide-react";
import { Loading, Notice } from "@/components/kit";
import { post, roles, useData, useTask } from "@/components/interviews/shared";
import Revisit from "@/components/interviews/Revisit";
import s from "@/components/interviews/practice.module.css";
import type { InterviewOverview, ApplicationBoard } from "@/lib/types";
import { formatShortDate, INTERVIEW_TYPE_LABELS, topicLabel } from "@/lib/format";

const rounds = ["tech_1", "tech_2", "comprehensive", "hr"];
const tabs = [
  ["practice", "新建练习"],
  ["review", "复习计划"],
  ["mistakes", "错题二刷"],
  ["history", "面试记录"],
];
type RecordItem = InterviewOverview["sessions"][number];

function Sessions() {
  const { data, reload, error } = useData<{ items: RecordItem[] }>("/interviews/sessions");
  if (error) return <Notice retry={reload}>{error}</Notice>;
  if (!data) return <Loading />;
  const examples = data.items.filter((item) => item.is_demo).length;
  return (
    <section className="panel stack">
      <div className="between">
        <h2 className={s.headingIcon}>
          <History />
          面试记录
        </h2>
        <span className="badge">
          {data.items.length - examples} 场{examples > 0 && ` · 另有 ${examples} 份示例`}
        </span>
      </div>
      {!data.items.length && (
        <p className="empty">开始一场练习后，就可以在这里继续作答或查看复盘。</p>
      )}
      <div className={s.rows}>
        {data.items.map((item) => (
          <SessionRow key={item.id} item={item} />
        ))}
      </div>
    </section>
  );
}

function SessionRow({ item }: { item: RecordItem }) {
  const done = item.status === "completed";
  const action = done ? "查看报告" : item.status === "active" ? "继续作答" : "";
  return (
    <div className={s.lineItem}>
      <div>
        <strong>
          {item.session_kind === "real_audio_review"
            ? "录音复盘"
            : INTERVIEW_TYPE_LABELS[item.interview_type] || "模拟面试"}
        </strong>
        <p className="muted">{formatShortDate(item.created_at)}</p>
      </div>
      <div className="row">
        {item.total_score != null && <span className={s.score}>{item.total_score} 分</span>}
        {action ? (
          <Link className={s.link} href={"/interviews/" + item.id + (done ? "/report" : "")}>
            {done && item.is_demo ? "示例报告" : action}
            <ChevronRight size={15} />
          </Link>
        ) : (
          <span className="muted">{item.status === "failed" ? "处理失败" : "分析中"}</span>
        )}
      </div>
    </div>
  );
}

function Form() {
  const params = useSearchParams();
  const router = useRouter();
  const board = useData<ApplicationBoard>("/applications/board");
  const [mode, setMode] = useState("text");
  const [role, setRole] = useState(
    roles.find((r) => r.value === params.get("role_category"))?.value ?? "",
  );
  const [focus, setFocus] = useState(params.get("focus") || "");
  const [round, setRound] = useState(
    role === "behavior" || focus.startsWith("beh.") ? "hr" : "tech_1",
  );
  const [application, setApplication] = useState(params.get("application_id") || "");
  const [days, setDays] = useState("");
  const [count, setCount] = useState(focus ? 1 : 6);
  const { busy, run, error } = useTask();
  const cards = board.data?.columns.flatMap((c) => c.items) ?? [];
  const card = cards.find((c) => c.id === application);
  const nearest = card?.next_interview_at;
  const daysLeft =
    days !== ""
      ? Number(days)
      : nearest
        ? Math.max(0, Math.floor((Date.parse(nearest) - Date.now()) / 86400000))
        : null;
  const stale = !!application && !!board.data && !card;
  function start() {
    return run(async () => {
      const result = await post<{ session: { id: string } }>("/interviews/sessions", {
        mode,
        ...(mode === "voice" && { prepare_read_aloud: true }),
        total_questions: count,
        interview_type: round,
        role_category: round === "hr" ? "behavior" : role || null,
        application_id: application || null,
        days_until_interview: days === "" ? null : Number(days),
        focus_topic_keys: focus ? [focus] : [],
      });
      router.push("/interviews/" + result.session.id);
    });
  }
  return (
    <form
      className="panel stack"
      onSubmit={(e) => {
        e.preventDefault();
        void start();
      }}
    >
      <div className="between">
        <h2>这次怎么练？</h2>
        <span className="badge">{count} 道主问题</span>
      </div>
      {focus && (
        <div className={s.callout}>
          <div className="between">
            专项考点 · {topicLabel(focus)}
            <button
              type="button"
              className="icon-button"
              onClick={() => setFocus("")}
              aria-label="取消专项考点"
            >
              <X size={16} />
            </button>
          </div>
        </div>
      )}
      <fieldset className="row">
        <legend>回答方式</legend>
        {(["text", "voice"] as const).map((option) => (
          <button
            className={s.option}
            key={option}
            type="button"
            aria-pressed={mode === option}
            onClick={() => setMode(option)}
          >
            {option === "text" ? (
              <>
                <TextCursorInput size={18} />
                文字作答
              </>
            ) : (
              <>
                <Mic size={18} />
                语音面试
              </>
            )}
          </button>
        ))}
      </fieldset>
      <label className="field">
        关联投递
        <select value={application} onChange={(e) => setApplication(e.target.value)}>
          {application && !card && (
            <option value={application}>{stale ? "该投递已不存在" : "正在确认投递…"}</option>
          )}
          <option value="">不关联，直接练习</option>
          {cards.map((c) => (
            <option value={c.id} key={c.id}>
              {c.company} · {c.title}
            </option>
          ))}
        </select>
      </label>
      {board.error && <Notice retry={board.reload}>{board.error}</Notice>}
      <div className={s.pair}>
        <label className="field">
          面试轮次
          <select value={round} onChange={(e) => setRound(e.target.value)}>
            {rounds.map((r) => (
              <option key={r} value={r}>
                {INTERVIEW_TYPE_LABELS[r]}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          岗位方向
          <select
            value={round === "hr" ? "behavior" : role}
            disabled={round === "hr"}
            onChange={(e) => setRole(e.target.value)}
          >
            <option value="">自动匹配</option>
            {roles.map((r) => (
              <option key={r.value} value={r.value}>
                {r.label}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          题目数量
          <select value={count} onChange={(e) => setCount(Number(e.target.value))}>
            {Array.from({ length: 12 }, (_, i) => (
              <option key={i} value={i + 1}>
                {i + 1} 道
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          距离面试（天）
          <input
            type="number"
            min={0}
            max={3650}
            value={days}
            placeholder={nearest ? String(daysLeft) : "自动读取日程"}
            onChange={(e) => setDays(e.target.value)}
          />
        </label>
      </div>
      <div className={s.callout}>
        <strong className={s.headingIcon}>
          <CalendarDays />
          {daysLeft == null
            ? "按你的准备情况选题"
            : daysLeft <= 3
              ? "临考冲刺"
              : daysLeft <= 14
                ? "查漏补缺"
                : "拓展练习"}
        </strong>
        {daysLeft == null
          ? "关联投递后，会根据下次面试时间调整题目。"
          : daysLeft <= 3
            ? "重点回看岗位要求和薄弱考点。"
            : daysLeft <= 14
              ? "结合岗位和最近的作答记录分配新题与复习题。"
              : "扩大考点覆盖，尽量先练还没遇到的题。"}
      </div>
      {error && <Notice>{error}</Notice>}
      <button className="button" disabled={busy || stale || Boolean(application && !board.data)}>
        <Play size={16} />
        {busy ? "正在选题…" : "开始模拟面试"}
      </button>
    </form>
  );
}

function Recent() {
  const { data, reload, error } = useData<InterviewOverview>("/interviews");
  if (error) return <Notice retry={reload}>{error}</Notice>;
  if (!data) return <Loading />;
  const topic = data.recommended_topic;
  const recent = data.sessions.slice(0, 4);
  const onlyExamples = recent.length > 0 && recent.every((item) => item.is_demo);
  return (
    <aside className="stack">
      {data.continue_session && (
        <Link href={"/interviews/" + data.continue_session.id} className="button secondary">
          <Play size={16} />
          继续上次面试
        </Link>
      )}
      <section className="panel stack">
        <h2 className={s.headingIcon}>
          <ListChecks />
          练习重点
        </h2>
        {topic ? (
          <>
            <strong>{topic.label || topicLabel(topic.topic_key)}</strong>
            <Link
              className={s.link}
              href={"/question-bank?focus=" + encodeURIComponent(topic.topic_key)}
            >
              查看相关题目
              <ArrowUpRight size={15} />
            </Link>
          </>
        ) : (
          <p className="muted">从一次真实回答开始。完成面试后，会根据你的失分点推荐下一次练习。</p>
        )}
        {data.issues?.length > 0 && (
          <details>
            <summary>待加强的问题（{data.issues.length}）</summary>
            <div className={s.rows}>
              {data.issues.map((issue, i) => (
                <Link
                  className={s.lineItem}
                  key={i}
                  href={"/interviews?focus=" + encodeURIComponent(issue.topic_key)}
                >
                  {issue.title}
                  <ChevronRight size={15} />
                </Link>
              ))}
            </div>
          </details>
        )}
        <hr className={s.rule} />
        <p className="muted">
          已评估 {data.memory_summary.assessed_topics} 个考点，掌握{" "}
          {data.memory_summary.mastered_topics} 个，待加强 {data.memory_summary.gap_topics} 个。
        </p>
      </section>
      <section className="panel stack">
        <div className="between">
          <h2>{onlyExamples ? "练习示例" : "最近练习"}</h2>
          <Link className={s.link} href="/interviews?tab=history">
            全部记录
          </Link>
        </div>
        {recent.length ? (
          <div className={s.rows}>
            {recent.map((item) => (
              <SessionRow key={item.id} item={item} />
            ))}
          </div>
        ) : (
          <p className="muted">还没有面试记录。</p>
        )}
      </section>
    </aside>
  );
}

function Hub() {
  const params = useSearchParams();
  const router = useRouter();
  const tab = tabs.find(([key]) => key === params.get("tab"))?.[0] ?? "practice";
  return (
    <div className={"page " + s.workspace}>
      <header className="heading">
        <div>
          <h1>模拟面试</h1>
          <p>练一场，看看哪些回答还可以说得更具体。</p>
        </div>
        <div className="row">
          <Link className="button secondary" href="/question-bank">
            面试题库
          </Link>
          <Link className="button secondary" href="/reviews">
            <Headphones size={16} />
            录音复盘
          </Link>
        </div>
      </header>
      <div
        className="tabs"
        role="tablist"
        aria-label="面试工具"
        onKeyDown={(event) => {
          const buttons = Array.from(event.currentTarget.querySelectorAll("button"));
          const index = buttons.indexOf(event.target as HTMLButtonElement);
          const next =
            event.key === "ArrowRight"
              ? index + 1
              : event.key === "ArrowLeft"
                ? index - 1
                : event.key === "Home"
                  ? 0
                  : event.key === "End"
                    ? buttons.length - 1
                    : null;
          if (next === null) return;
          event.preventDefault();
          const button = buttons[(next + buttons.length) % buttons.length];
          button.focus();
          button.click();
        }}
      >
        {tabs.map(([key, label]) => (
          <button
            role="tab"
            key={key}
            aria-selected={tab === key}
            tabIndex={tab === key ? 0 : -1}
            id={"tab-" + key}
            aria-controls="practice-content"
            onClick={() => {
              const next = new URLSearchParams(params.toString());
              next.set("tab", key);
              router.replace("/interviews?" + next, { scroll: false });
            }}
          >
            {label}
          </button>
        ))}
      </div>
      <section id="practice-content" role="tabpanel" aria-labelledby={"tab-" + tab}>
        {tab === "history" ? (
          <Sessions />
        ) : tab === "review" || tab === "mistakes" ? (
          <Revisit key={tab} mistakes={tab === "mistakes"} />
        ) : (
          <div className="split">
            <Form key={params.toString()} />
            <Recent />
          </div>
        )}
      </section>
    </div>
  );
}
export default function InterviewsPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Hub />
    </Suspense>
  );
}
