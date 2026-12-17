"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Printer, RefreshCw } from "lucide-react";
import { ApiError, apiRequest } from "@/lib/api";
import { formatShortDate } from "@/lib/format";
import { Loading, Notice } from "@/components/kit";
import { save, useAction } from "@/components/career/workflow";
import css from "@/components/career/career.module.css";

type Topic = { topic_key: string; topic_label: string };
type Sprint = {
  content: {
    company: string;
    job_title: string;
    generated_at: string;
    hours_until_interview: number | null;
    top_questions: (Topic & { question_text: string; answer_skeleton: string[] })[];
    rescue_cards: (Topic & { tips: string[]; severity: string; status: string })[];
    resume_metrics: string[];
    reverse_questions: string[];
  };
};

export default function SprintPage() {
  const { applicationId } = useParams<{ applicationId: string }>();
  return <SprintReader key={applicationId} applicationId={applicationId} />;
}

function SprintReader({ applicationId }: { applicationId: string }) {
  const path = "/sprint/" + encodeURIComponent(applicationId);
  const action = useAction();
  const [pack, setPack] = useState<Sprint | null>();
  const [error, setError] = useState("");
  const [refresh, retry] = useState(0);
  const [reveal, setReveal] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    setError("");
    setPack(undefined);
    apiRequest<Sprint>(path, { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setPack(data);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiError && err.status === 404 && err.message.includes("还没有生成"))
          setPack(null);
        else setError(err instanceof Error ? err.message : "暂时无法读取冲刺包");
      });
    return () => controller.abort();
  }, [path, refresh]);
  const content = pack?.content;
  function generate() {
    void action.run(async () => {
      const result = await save<Sprint>(path + "/generate", "POST");
      setPack(result);
    });
  }

  return (
    <div className="page">
      <header className="heading">
        <div>
          <Link href="/board" className={css.screenOnly}>
            返回投递看板
          </Link>
          <h1 className={css.content}>
            {content ? content.company + " · " + content.job_title : "面试冲刺包"}
          </h1>
        </div>
        {content && (
          <div className={"row " + css.screenOnly}>
            <button className="button secondary" onClick={() => window.print()}>
              <Printer size={16} />
              打印或导出 PDF
            </button>
            <button className="button secondary" disabled={action.busy} onClick={generate}>
              <RefreshCw size={16} />
              {action.busy ? "整理中…" : "重新生成"}
            </button>
            <Link className="button" href={"/interviews?application_id=" + applicationId}>
              开始模拟面试
            </Link>
          </div>
        )}
      </header>
      {error ? (
        <Notice retry={() => retry((n) => n + 1)}>{error}</Notice>
      ) : (
        pack === undefined && <Loading />
      )}
      {action.error && <Notice retry={generate}>{action.error}</Notice>}
      {pack === null && (
        <div className={"panel empty " + css.empty}>
          <h2>整理这场面试的准备要点</h2>
          <p>结合岗位要求、简历和练习记录，准备高频题、复习重点和反问清单。</p>
          <button className="button" disabled={action.busy} onClick={generate}>
            {action.busy ? "整理中…" : "生成冲刺包"}
          </button>
        </div>
      )}
      {content && (
        <>
          <div className={css.summary}>
            <strong>面试冲刺包</strong>
            <span>{formatShortDate(content.generated_at)} 生成</span>
            {content.hours_until_interview != null && (
              <span>生成时距面试 {content.hours_until_interview} 小时</span>
            )}
          </div>
          <div className={"split " + css.sprint} key={content.generated_at}>
            <section className="stack panel">
              <div className="row between">
                <h2>高频问题</h2>
                <button
                  className={"button secondary " + css.screenOnly}
                  aria-pressed={reveal}
                  onClick={() => setReveal(!reveal)}
                >
                  {reveal ? "收起提纲" : "展开全部提纲"}
                </button>
              </div>
              {!content.top_questions.length && (
                <p className="muted">没有提取到问题，可以先补充岗位要求。</p>
              )}
              {content.top_questions.map((question, i) => (
                <details key={i} open={reveal} className={css.question}>
                  <summary>
                    <span className="badge">{question.topic_label}</span>
                    <h3>{question.question_text}</h3>
                  </summary>
                  <ol>
                    {question.answer_skeleton.map((step, i) => (
                      <li key={i}>{step}</li>
                    ))}
                  </ol>
                  <Link
                    className={css.screenOnly}
                    href={
                      "/interviews?application_id=" +
                      applicationId +
                      "&focus=" +
                      encodeURIComponent(question.topic_key)
                    }
                  >
                    单独练习这个考点
                  </Link>
                </details>
              ))}
            </section>
            <aside className="stack">
              {content.rescue_cards.length > 0 && (
                <section className="panel stack">
                  <h2>优先复习</h2>
                  {content.rescue_cards.map((topic, i) => (
                    <div key={i} className={css.divided}>
                      <div className="between">
                        <h3>{topic.topic_label}</h3>
                        <span className={topic.severity === "high" ? css.amber : "badge"}>
                          {topic.status === "gap" ? "待补强" : "建议复习"}
                        </span>
                      </div>
                      <ul>
                        {topic.tips.map((text, n) => (
                          <li key={n}>{text}</li>
                        ))}
                      </ul>
                    </div>
                  ))}
                </section>
              )}
              {content.resume_metrics.length > 0 && (
                <section className="panel stack">
                  <h2>简历中的数字</h2>
                  <ul>
                    {content.resume_metrics.map((item, i) => (
                      <li key={i}>{item}</li>
                    ))}
                  </ul>
                </section>
              )}
              <section className="panel stack">
                <h2>可以这样反问</h2>
                <ul>
                  {content.reverse_questions.map((item, i) => (
                    <li key={i}>{item}</li>
                  ))}
                </ul>
              </section>
            </aside>
          </div>
        </>
      )}
    </div>
  );
}
