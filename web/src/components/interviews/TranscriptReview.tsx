import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, ArrowRight } from "lucide-react";
import { Loading, Notice } from "@/components/kit";
import { ApiError } from "@/lib/api";
import { formatClock } from "@/lib/format";
import { post, useData, useTask } from "./shared";
import s from "./practice.module.css";
import t from "./transcript.module.css";

export type ReviewJob = { job_id: string; session_id: string };
type Segment = {
  id: number;
  start_seconds: number;
  end_seconds: number;
  speaker: string;
  text: string;
};
type Transcript = ReviewJob & {
  reason: "speaker_labels" | "segmentation";
  segments: Segment[];
};
const choices = [
  ["interviewer", "提问"],
  ["candidate", "回答"],
  ["followup", "追问"],
  ["ignore", "忽略"],
] as const;
type Role = (typeof choices)[number][0];
type Roles = Partial<Record<number, Role>>;

// Ignore unrelated speech before merging adjacent fragments of the same role.
function checkOrder(segments: Segment[], roles: Roles) {
  let previous: Role | undefined;
  let questions = 0;
  let followups = 0;
  let lastQuestion = 0;
  for (const { id } of segments) {
    const role = roles[id];
    if (!role || role === "ignore" || role === previous) continue;
    if (role === "candidate") {
      if (!previous) return { id, message: "请先标出面试官的提问，再标回答。" };
    } else {
      if (role === "followup" && previous !== "candidate")
        return { id, message: "追问只能接在回答之后。" };
      if (role === "interviewer") {
        if (previous === "followup") return { id: lastQuestion, message: "这条追问缺少回答。" };
        if (++questions > 40) return { id, message: "每场最多可复盘 40 个主问题。" };
        followups = 0;
      } else if (++followups > 12) {
        return { id, message: "每个主问题最多可有 12 条追问。" };
      }
      lastQuestion = id;
    }
    previous = role;
  }
  if (!previous) return { id: segments[0].id, message: "至少需要一组完整的问答。" };
  if (previous !== "candidate") return { id: lastQuestion, message: "这段提问或追问缺少回答。" };
}

const SegmentRow = memo(function SegmentRow({
  segment,
  role,
  disabled,
  assign,
}: {
  segment: Segment;
  role?: Role;
  disabled: boolean;
  assign: (id: number, role: Role) => void;
}) {
  const { id, start_seconds, end_seconds, speaker, text } = segment;
  return (
    <li className={t.segment} id={"segment-" + id}>
      <div>
        <div className={t.meta}>
          <strong>第 {id} 段</strong>
          <span>{formatClock(Math.floor(start_seconds))} – {formatClock(Math.floor(end_seconds))}</span>
          {speaker && <span>{speaker}</span>}
        </div>
        <p id={"line-" + id}>{text}</p>
      </div>
      <fieldset
        className={t.choices}
        aria-label={"第 " + id + " 段"}
        aria-describedby={"line-" + id}
        disabled={disabled}
      >
        {choices.map(([value, label]) => (
          <label key={value}>
            <input
              type="radio"
              name={"role-" + id}
              value={value}
              checked={role === value}
              onChange={() => assign(id, value)}
            />
            {label}
          </label>
        ))}
      </fieldset>
    </li>
  );
});

export default function TranscriptReview({
  sessionId,
  onConfirm,
  onBack,
}: {
  sessionId: string;
  onConfirm: (job: ReviewJob) => void;
  onBack: () => void;
}) {
  const path = "/reviews/" + encodeURIComponent(sessionId);
  const { data, error, reload } = useData<Transcript>(path + "/transcript");
  const [roles, setRoles] = useState<Roles>({});
  const [stale, setStale] = useState(false);
  const task = useTask();
  const locked = task.busy || stale;
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => title.current?.focus(), []);
  const speakers = useMemo(() => {
    const counts = new Map<string, number>();
    for (const { speaker } of data?.segments ?? []) {
      if (speaker?.trim()) counts.set(speaker, (counts.get(speaker) ?? 0) + 1);
    }
    return counts.size > 1 ? [...counts].filter(([, count]) => count > 1) : [];
  }, [data]);
  const assign = useCallback((id: number, role: Role) => {
    setRoles((current) => ({ ...current, [id]: role }));
  }, []);
  const segments = data?.segments ?? [];
  const missing = segments.find(({ id }) => !roles[id]);
  const issue = !missing && segments.length ? checkOrder(segments, roles) : undefined;
  const target = missing ?? issue;
  function locate() {
    const row = document.getElementById("segment-" + target?.id);
    row?.scrollIntoView?.({ block: "center" });
    const radio = row?.querySelector<HTMLInputElement>("input:checked") ?? row?.querySelector("input");
    radio?.focus({ preventScroll: true });
  }
  function markSpeaker(speaker: string, role: Role) {
    const next = { ...roles };
    for (const segment of segments) {
      if (segment.speaker === speaker && !next[segment.id]) next[segment.id] = role;
    }
    setRoles(next);
  }
  function confirm() {
    if (!data || !segments.length || target || locked) return;
    void task.run(async () => {
      try {
        const job = await post<ReviewJob>(path + "/confirm-transcript", {
          job_id: data.job_id,
          assignments: segments.map(({ id }) => ({ id, role: roles[id] })),
        });
        if (!job.job_id || job.job_id === data.job_id || job.session_id !== sessionId) {
          setStale(true);
          throw new Error("未收到新的评分任务编号，请查看最新录音记录。");
        }
        onConfirm(job);
      } catch (error) {
        if (error instanceof ApiError && [404, 409].includes(error.status)) setStale(true);
        throw error;
      }
    });
  }
  return (
    <div className={"page " + s.workspace}>
      <header className="heading">
        <h1 ref={title} tabIndex={-1} className={t.title}>核对转写</h1>
        <button className="button secondary" onClick={onBack} disabled={task.busy}>
          <ArrowLeft size={16} />
          返回录音记录
        </button>
      </header>
      {error ? (
        <Notice retry={reload}>{error}</Notice>
      ) : !data ? (
        <Loading />
      ) : !segments.length || !data.job_id || data.session_id !== sessionId ? (
        <Notice retry={reload}>没有可核对的转写，请返回录音记录重新上传。</Notice>
      ) : (
        <section className="panel stack">
          <div className={s.callout}>
            <strong>
              {data.reason === "speaker_labels" ? "未能区分说话人" : "未能确定问答边界"}
              ，请逐段标记原话。
            </strong>
            <p>
              面试官开新题选「提问」，你的发言选「回答」。答完后面试官继续问同一题选「追问」，寒暄或无关内容选「忽略」。
              跳过忽略项后，连续相同的标记会合并。每次提问和追问都需要回答。
            </p>
          </div>
          {speakers.length > 0 && (
            <details>
              <summary>按说话人批量标记未选片段</summary>
              <div className={s.rows}>
                {speakers.map(([speaker, count]) => (
                  <div className={s.lineItem} key={speaker}>
                    <strong>{speaker} · {count} 段</strong>
                    <div className="row">
                      {choices.slice(0, 2).map(([role, label]) => (
                        <button
                          key={role}
                          className="button secondary"
                          aria-label={speaker + " 未选片段标为" + label}
                          disabled={locked || !segments.some((item) => item.speaker === speaker && !roles[item.id])}
                          onClick={() => markSpeaker(speaker, role)}
                        >
                          标为{label}
                        </button>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
              <small className="muted">请再逐段检查，可单独改为追问或忽略。</small>
            </details>
          )}
          <ol className={s.rows}>
            {segments.map((segment) => (
              <SegmentRow key={segment.id} segment={segment} role={roles[segment.id]} disabled={locked} assign={assign} />
            ))}
          </ol>
          <footer className={t.actions}>
            {task.error && <Notice>{task.error}</Notice>}
            <div className="between">
              <div className="row">
                <strong role="status">已标记 {Object.keys(roles).length} / {segments.length} 段</strong>
                {issue && <span className={s.warn} role="alert">{issue.message}</span>}
                {target && <button className={s.link} onClick={locate}>定位第 {target.id} 段</button>}
              </div>
              {stale ? (
                <button className="button" onClick={onBack}>查看最新记录</button>
              ) : (
                <button className="button" disabled={task.busy || !!target} onClick={confirm}>
                  {task.busy ? "正在提交…" : "确认并继续复盘"}
                  <ArrowRight size={16} />
                </button>
              )}
            </div>
          </footer>
        </section>
      )}
    </div>
  );
}
