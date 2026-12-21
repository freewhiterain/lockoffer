"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import {
  ArrowRight,
  ArrowUpRight,
  CalendarDays,
  ClipboardList,
  Compass,
  FileText,
  BriefcaseBusiness,
  LibraryBig,
  MessagesSquare,
  Clock3,
  History,
  Play,
  ChevronRight,
} from "lucide-react";
import { Flight } from "@/components/Flight";
import { Loading, Notice } from "@/components/kit";
import { loadAuthSession } from "@/lib/auth";
import { interviewWait, scheduleHref } from "@/lib/schedule";
import type {
  DashboardOverview,
  KnowledgeGraph,
  KnowledgeGraphNode,
} from "@/lib/types";
import KnowledgeCompass from "@/components/dashboard/KnowledgeCompass";
import NodeInspector from "@/components/dashboard/NodeInspectorDrawer";
import { useResource } from "@/components/dashboard/useResource";
import css from "@/components/dashboard/dashboard.module.css";

const jumps = [
  ["board", BriefcaseBusiness],
  ["resumes", FileText],
  ["interviews", MessagesSquare],
  ["library", LibraryBig],
] as const;
function NextStep({ overview }: { overview: DashboardOverview }) {
  const event = overview.urgent_interview;
  const schedule = scheduleHref(event?.event_id);
  const href = event
    ? event.application_id
      ? event.sprint_href
      : schedule
    : overview.headline.primary_cta.href;
  return (
    <section className={css.feature}>
      <Flight />
      <div>
        <span className={css.kicker}>
          {event ? (
            <>
              <Clock3 size={16} /> 距下场面试{" "}
              {interviewWait(event.minutes_left ?? event.hours_left * 60)}
            </>
          ) : (
            <>
              <Compass size={16} /> 下一步
            </>
          )}
        </span>
        <h2>{event ? event.title : overview.headline.title}</h2>
        <p>
          {event
            ? event.application_id
              ? "回顾岗位要求，挑出值得再练一次的问题。"
              : "提前确认地点和时间，给自己留出准备的余地。"
            : overview.headline.subtitle}
        </p>
        <div className="row">
          <Link className="button" href={href}>
            {event
              ? event.application_id
                ? "进入面试冲刺"
                : "查看日程"
              : href.includes("focus=")
                ? "开始专项练习"
                : "开始模拟面试"}
            <ArrowRight size={16} />
          </Link>
          {event?.application_id && <Link href={schedule}>查看日程</Link>}
          {!event && (
            <Link
              href={
                overview.headline.secondary_cta.href === "/dashboard"
                  ? "#skills"
                  : overview.headline.secondary_cta.href
              }
            >
              {overview.headline.secondary_cta.label}
            </Link>
          )}
        </div>
      </div>
    </section>
  );
}
function Practice({
  topics = [],
  open,
}: {
  topics: DashboardOverview["headline"]["practice_topics"];
  open: (id: string) => void;
}) {
  return (
    <section className={"panel " + css.focus} aria-labelledby="practice-title">
      <div className="between">
        <h2 id="practice-title">今日练习</h2>
        <Link href="/question-bank">
          去题库 <ArrowUpRight size={15} />
        </Link>
      </div>
      {topics.map((topic, i) => (
        <div className={css.lesson} key={topic.topic_key}>
          <span>{String(i + 1).padStart(2, "0")}</span>
          <button onClick={() => open(topic.topic_key)}>{topic.topic_label}</button>
          <Link href={topic.href} aria-label={"练习" + topic.topic_label}>
            <Play size={14} fill="currentColor" />
          </Link>
        </div>
      ))}
      {!topics.length && (
        <div className="stack">
          <p className="muted">
            先从熟悉的岗位选一道题。练习后，这里会按掌握情况推荐考点。
          </p>
          <Link className="button secondary" href="/question-bank">
            选择第一道题 <ArrowRight size={16} />
          </Link>
        </div>
      )}
    </section>
  );
}

export default function Dashboard() {
  return (
    <Suspense fallback={<Loading />}>
      <Overview />
    </Suspense>
  );
}

function Overview() {
  const {
    data: overview,
    error,
    retry,
  } = useResource<DashboardOverview>("/dashboard/overview");
  const graph = useResource<KnowledgeGraph>("/dashboard/graph");
  const topic = useSearchParams().get("topic") ?? "";
  const [selected, setSelected] = useState(topic);
  useEffect(() => setSelected(topic), [topic]);
  function open(next: string) {
    setSelected(next);
    if (!topic) return;
    const url = new URL(window.location.href);
    if (next) url.searchParams.set("topic", next);
    else url.searchParams.delete("topic");
    window.history.replaceState(null, "", url);
  }
  const now = new Date();
  const user = loadAuthSession()?.user;
  if (error) return <Notice retry={retry}>{error}</Notice>;
  if (!overview) return <Loading />;
  return (
    <div className="page">
      <header className={"heading " + css.greeting}>
        <div>
          <h1>你好，{user?.name || "求职者"}</h1>
          <p>
            {now.toLocaleDateString("zh-CN", {
              month: "long",
              day: "numeric",
            })}{" "}
            {now.toLocaleDateString("zh-CN", { weekday: "long" })}
            {user?.target_role ? "　·　" + user.target_role : ""}
          </p>
        </div>
        <div className="row">
          {!overview.urgent_interview ? (
            <Link
              href={overview.quick_cards.schedule?.href ?? "/schedule"}
              className="button secondary"
            >
              <CalendarDays size={17} />
              我的日程
            </Link>
          ) : (
            <Link className="button" href="/interviews">
              <MessagesSquare size={17} />
              模拟面试
            </Link>
          )}
        </div>
      </header>
      <div className={css.columns}>
        <NextStep overview={overview} />
        <Practice topics={overview.headline.practice_topics} open={open} />
      </div>
      <div className={"panel " + css.jumps}>
        {jumps.map(([key, Icon]) => {
          const item = overview.quick_cards[key];
          return item ? (
            <Link key={key} href={item.href}>
              <span>
                <Icon size={17} />
                {item.label}
                <ChevronRight size={15} />
              </span>
              <p title={item.summary}>{item.summary}</p>
            </Link>
          ) : null;
        })}
      </div>
      <div className={css.columns}>
        {graph.data ? (
          <KnowledgeCompass graph={graph.data} open={open} />
        ) : (
          <section id="skills" className={"panel stack " + css.skills}>
            <h2>能力图谱</h2>
            {graph.error ? (
              <Notice retry={graph.retry}>{graph.error}</Notice>
            ) : (
              <Loading />
            )}
          </section>
        )}
        <section className={"panel " + css.history}>
          <h2>
            <History size={18} />
            最近复盘
          </h2>
          {overview.timeline.length ? (
            overview.timeline.map((t) => (
              <Link key={t.id} href={t.href}>
                <time className="muted">
                  {new Date(t.occurred_at).toLocaleDateString("zh-CN", {
                    month: "short",
                    day: "numeric",
                  })}
                </time>
                <span>{t.title}</span>
                <ChevronRight size={16} />
              </Link>
            ))
          ) : (
            <div className={css.start}>
              <p>完成一次模拟面试，或上传面试录音，就能回看回答和改进建议。</p>
              <Link href="/reviews/upload">
                上传面试录音 <ArrowUpRight size={15} />
              </Link>
            </div>
          )}
          <Link href="/settings?tab=issues" className={css.issues}>
            <ClipboardList size={17} /> 待改进问题{" "}
            <b>{overview.open_issues_count}</b>
            <ChevronRight size={16} />
          </Link>
        </section>
      </div>
      {selected && (
        <NodeInspector
          key={selected}
          topic={selected}
          close={() => open("")}
          related={neighbors(graph.data, selected)}
          open={open}
        />
      )}
    </div>
  );
}
function neighbors(
  graph: KnowledgeGraph | undefined,
  key: string,
): KnowledgeGraphNode[] {
  if (!graph) return [];
  const ids = new Set(
    graph.edges.flatMap((e) =>
      e.source === key ? [e.target] : e.target === key ? [e.source] : [],
    ),
  );
  return graph.nodes.filter((node) => ids.has(node.id));
}
