"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  ArrowLeft,
  ArrowUpRight,
  CalendarDays,
  Check,
  ChevronDown,
  FileText,
  Printer,
  RefreshCw,
} from "lucide-react";
import { ApiError, apiRequest } from "@/lib/api";
import { formatShortDate } from "@/lib/format";
import { Loading, Notice } from "@/components/kit";
import { message, save, useAction } from "@/components/career/workflow";
import css from "./sprint.module.css";

type Step = { title: string; minutes: number; tasks: string[] };
type Topic = { topic_key: string; topic_label: string };
type Question = Topic & {
  basis?: string;
  resume_evidence?: string | null;
  question_text: string;
  answer_skeleton: string[];
};
type Content = {
  company: string;
  job_title: string;
  generated_at: string;
  interview_at?: string | null;
  resume_version?: number | null;
  preparation_plan?: Step[];
  top_questions: Question[];
  rescue_cards: (Topic & { tips: string[]; severity: string; status: string })[];
  resume_metrics: string[];
  reverse_questions: string[];
};
type Sprint = { content: Content };

export default function SprintPage() {
  const { applicationId } = useParams<{ applicationId: string }>();
  return <SprintReader key={applicationId} applicationId={encodeURIComponent(applicationId)} />;
}

function useSprint(path: string) {
  const action = useAction();
  const [pack, setPack] = useState<Sprint | null>();
  const [error, setError] = useState("");
  const read = useRef<AbortController | null>(null);
  const generating = useRef(false);

  const refresh = useCallback(async () => {
    if (generating.current || read.current) return;
    const controller = new AbortController();
    read.current = controller;
    setError("");
    try {
      const result = await apiRequest<Sprint>(path, { signal: controller.signal });
      if (!controller.signal.aborted) setPack(result);
    } catch (cause) {
      if (controller.signal.aborted) return;
      if (
        cause instanceof ApiError &&
        cause.status === 404 &&
        cause.message.includes("还没有生成")
      ) {
        setPack(null);
      } else {
        if (cause instanceof ApiError && [401, 403, 404].includes(cause.status)) setPack(undefined);
        setError(message(cause));
      }
    } finally {
      if (read.current === controller) read.current = null;
    }
  }, [path]);

  useEffect(() => {
    void refresh();
    window.addEventListener("focus", refresh);
    return () => {
      window.removeEventListener("focus", refresh);
      read.current?.abort();
      read.current = null;
    };
  }, [refresh]);

  function generate() {
    void action.run(async () => {
      generating.current = true;
      read.current?.abort();
      read.current = null;
      setError("");
      try {
        setPack(await save<Sprint>(path + "/generate", "POST"));
      } catch (cause) {
        if (cause instanceof ApiError && cause.status === 409) setPack(null);
        throw cause;
      } finally {
        generating.current = false;
      }
    });
  }

  return { pack, error, refresh, generate, action };
}

function SprintReader({ applicationId }: { applicationId: string }) {
  const { pack, error, refresh, generate, action } = useSprint("/sprint/" + applicationId);
  const content = pack?.content;
  const practice = "/interviews?application_id=" + applicationId;

  return (
    <div className={"page " + css.reader}>
      <header className="heading">
        <div className={css.title}>
          <Link href="/board" className={css.screenOnly}>
            <ArrowLeft size={15} /> 返回投递看板
          </Link>
          <h1>{content ? content.company + " · " + content.job_title : "面试冲刺包"}</h1>
          {content && (
            <div className={css.meta}>
              <span>
                <CalendarDays size={16} />
                {content.interview_at ? (
                  <>
                    面试时间{" "}
                    <time dateTime={content.interview_at}>
                      {formatShortDate(content.interview_at)}
                    </time>
                  </>
                ) : (
                  <Link href={"/schedule?application_id=" + applicationId}>安排面试</Link>
                )}
              </span>
              {content.resume_version != null && (
                <span>
                  <FileText size={16} />
                  投递简历 v{content.resume_version}
                </span>
              )}
            </div>
          )}
        </div>
        {content && (
          <div className={"row " + css.screenOnly}>
            <button className="button ghost" onClick={() => window.print()}>
              <Printer size={16} />
              打印或导出 PDF
            </button>
            <button className="button secondary" disabled={action.busy} onClick={generate}>
              <RefreshCw size={16} />
              {action.busy ? "整理中…" : "重新生成"}
            </button>
            <Link className="button" href={practice}>
              开始模拟面试
            </Link>
          </div>
        )}
      </header>
      {error ? <Notice retry={refresh}>{error}</Notice> : pack === undefined && <Loading />}
      {action.error && <Notice retry={generate}>{action.error}</Notice>}
      {pack === null && (
        <div className="panel stack">
          <h2>整理这场面试的准备要点</h2>
          <p>结合岗位要求、投递简历和练习记录，准备面试题、复习重点和反问清单。</p>
          <div>
            <button className="button" disabled={action.busy} onClick={generate}>
              {action.busy ? "整理中…" : "生成冲刺包"}
            </button>
          </div>
        </div>
      )}
      {content && (
        <>
          {!!content.preparation_plan?.length && (
            <Preparation key={content.generated_at} steps={content.preparation_plan} />
          )}
          <div className={css.columns}>
            <Practice
              key={content.generated_at}
              questions={content.top_questions}
              href={practice}
            />
            <Review content={content} />
          </div>
        </>
      )}
    </div>
  );
}

function useSelection() {
  const [selected, setSelected] = useState<Set<string>>(new Set());
  function toggle(key: string) {
    setSelected((previous) => {
      const next = new Set(previous);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }
  return { selected, toggle, setSelected };
}

function Preparation({ steps }: { steps: Step[] }) {
  const { selected: checked, toggle } = useSelection();
  const tasks = steps.flatMap((step) => step.tasks);

  return (
    <section className={"panel " + css.plan} aria-label="面试准备">
      <div className="between">
        <h2>面试准备</h2>
        <span role="status">
          已完成 {tasks.filter((task) => checked.has(task)).length} / {tasks.length}
        </span>
      </div>
      <ol className={css.timeline}>
        {steps.map((step) => {
          const done = step.tasks.every((task) => checked.has(task));
          return (
            <li key={step.title}>
              <div className={css.phase}>
                <span className={done ? css.done : css.dot} aria-hidden="true">
                  {done && <Check size={12} strokeWidth={3} />}
                </span>
                <h3>{step.title}</h3>
                <span>{step.minutes > 0 ? step.minutes + " 分钟" : "现在"}</span>
              </div>
              {step.tasks.map((task) => (
                <label key={task}>
                  <input
                    type="checkbox"
                    checked={checked.has(task)}
                    onChange={() => toggle(task)}
                  />
                  <span>{task}</span>
                </label>
              ))}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

function Practice({ questions, href }: { questions: Question[]; href: string }) {
  const { selected: opened, toggle, setSelected: setOpened } = useSelection();
  const allOpen = opened.size === questions.length;

  return (
    <section className={"panel " + css.practice}>
      <div className="between">
        <h2>逐题练习</h2>
        {questions.length > 0 && (
          <button
            className={"button ghost " + css.screenOnly}
            aria-pressed={allOpen}
            onClick={() => setOpened(new Set(allOpen ? [] : questions.map((q) => q.topic_key)))}
          >
            {allOpen ? "收起提纲" : "展开全部提纲"}
          </button>
        )}
      </div>
      {!questions.length && <p className="muted">没有提取到问题，可以先补充岗位要求。</p>}
      {questions.map((question) => (
        <details key={question.topic_key} open={opened.has(question.topic_key)}>
          <summary
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                if (!event.repeat) toggle(question.topic_key);
              }
            }}
            onClick={(event) => {
              event.preventDefault();
              toggle(question.topic_key);
            }}
          >
            <div>
              <div className={css.context}>
                <strong>{question.topic_label}</strong>
                {question.basis && <span>{question.basis}</span>}
              </div>
              <h3>{question.question_text}</h3>
            </div>
            <ChevronDown size={18} aria-hidden="true" />
          </summary>
          <div className={css.answer}>
            <ol>
              {question.answer_skeleton.map((step) => (
                <li key={step}>{step}</li>
              ))}
            </ol>
            {question.resume_evidence && (
              <blockquote>
                <strong>投递简历原文</strong>
                <p>{question.resume_evidence}</p>
              </blockquote>
            )}
            <Link
              className={css.screenOnly}
              href={href + "&focus=" + encodeURIComponent(question.topic_key)}
            >
              单独练习这个考点 <ArrowUpRight size={16} />
            </Link>
          </div>
        </details>
      ))}
    </section>
  );
}

function Review({ content }: { content: Content }) {
  return (
    <aside className={css.review}>
      {content.rescue_cards.length > 0 && (
        <section>
          <h2>优先复习</h2>
          {content.rescue_cards.map((topic) => (
            <div key={topic.topic_key}>
              <h3>
                {topic.topic_label}
                <span>{topic.status === "gap" ? "待补强" : "建议复习"}</span>
              </h3>
              <ul>
                {topic.tips.map((text) => (
                  <li key={text}>{text}</li>
                ))}
              </ul>
            </div>
          ))}
        </section>
      )}
      {content.resume_metrics.length > 0 && (
        <section>
          <h2>简历中的数字</h2>
          <ul className={css.metrics}>
            {content.resume_metrics.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
          <p>逐个回想统计口径、对比基准和验证方式。</p>
        </section>
      )}
      {content.reverse_questions.length > 0 && (
        <section>
          <h2>可以这样反问</h2>
          <ul>
            {content.reverse_questions.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </section>
      )}
      <small>冲刺包生成于 {formatShortDate(content.generated_at)}</small>
    </aside>
  );
}
