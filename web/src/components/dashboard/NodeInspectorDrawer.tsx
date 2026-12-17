"use client";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { Dialog, Notice, Loading } from "@/components/kit";
import type { KnowledgeGraphNode, NodeDetailPayload } from "@/lib/types";
import { useResource } from "./useResource";
import css from "./dashboard.module.css";

function date(raw: string) {
  return new Date(raw).toLocaleDateString("zh-CN", {
    month: "long",
    day: "numeric",
  });
}
export default function NodeInspector({
  topic,
  close,
  related,
  open,
}: {
  topic: string;
  close: () => void;
  related: KnowledgeGraphNode[];
  open: (id: string) => void;
}) {
  const { data, error, retry } = useResource<NodeDetailPayload>(
    "/dashboard/graph/node/" + encodeURIComponent(topic),
  );
  return (
    <Dialog onClose={close} title={data?.state.topic_label ?? "考点详情"}>
      {error ? (
        <Notice retry={retry}>{error}</Notice>
      ) : !data ? (
        <Loading />
      ) : (
        <div className="stack">
          <div className={css.stats}>
            <span>
              掌握度{" "}
              <strong>
                {data.state.status === "unassessed"
                  ? "待评估"
                  : data.state.mastery_score + " 分"}
              </strong>
            </span>
            <span>
              置信度 <strong>{Math.round(100 * data.state.confidence)}%</strong>
            </span>
            {data.state.next_review_at && (
              <span>
                建议复习 <strong>{date(data.state.next_review_at)}</strong>
              </span>
            )}
          </div>
          {!!data.score_history.length && (
            <div>
              <h3>近期得分</h3>
              <div className={css.trend}>
                {data.score_history.slice(-12).map((s, i) => (
                  <div key={i} title={date(s.observed_at)}>
                    <span>{Math.round(s.score * 100)}</span>
                    <b style={{ height: Math.max(2, s.score * 44) }} />
                  </div>
                ))}
              </div>
            </div>
          )}
          {data.issues.length > 0 && (
            <div>
              <h3>改进方向</h3>
              {data.issues.map((i) => (
                <p key={i.issue_key}>{i.title}</p>
              ))}
            </div>
          )}
          <h3>评分依据</h3>
          {data.recent_observations.length === 0 && (
            <p className="muted">暂时还没有有效的回答记录。</p>
          )}
          {data.recent_observations.map((o) => (
            <blockquote className={css.quote} key={o.id}>
              <p>{o.quote}</p>
              <small>
                {date(o.observed_at)}
                {o.score != null
                  ? " · " + Math.round(o.score * 100) + " 分"
                  : ""}
              </small>
            </blockquote>
          ))}
          {related.length > 0 && (
            <div className="row">
              关联考点{" "}
              {related.map((n) => (
                <button
                  className="badge"
                  key={n.id}
                  onClick={() => open(n.data.topic_key)}
                >
                  {n.data.label}
                </button>
              ))}
            </div>
          )}
          {data.related_resumes.map((r) => (
            <Link key={r.id} className="eyebrow" href={"/resumes/" + r.id}>
              {r.title} · 版本 {r.version}
            </Link>
          ))}
          <div className="row">
            <Link
              className="button"
              href={"/interviews?focus=" + encodeURIComponent(topic)}
            >
              专项练习 <ArrowRight size={16} />
            </Link>
            <Link
              className="button secondary"
              href={"/question-bank?focus=" + encodeURIComponent(topic)}
            >
              查看相关面试题
            </Link>
          </div>
        </div>
      )}
    </Dialog>
  );
}
