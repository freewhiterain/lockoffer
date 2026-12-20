import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, ArrowRight, Headphones, Pause, Scissors, Undo2 } from "lucide-react";
import { Loading, Notice } from "@/components/kit";
import { ApiError } from "@/lib/api";
import { formatClock } from "@/lib/format";
import { post, useData, useTask } from "./shared";
import SegmentSplitter from "./SegmentSplitter";
import { segmentTimes, useRecordingPlayback, type Playback } from "./useRecordingPlayback";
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
type Part = { start: number; role?: Role };
type Edits = Partial<Record<number, Part[]>>;
type Entry = { id: number; part?: number; end?: number; role?: Role };
const unsplit: Part[] = [{ start: 0 }];

function suffix({ id, part }: Entry) {
  return part ? id + "-" + part : String(id);
}

function description({ id, part }: Entry) {
  return "第 " + id + " 段" + (part ? "第 " + part + " 部分" : "");
}

// Ignore unrelated speech before merging adjacent fragments of the same role.
function checkOrder(entries: Entry[]) {
  let previous: Role | undefined;
  let questions = 0;
  let followups = 0;
  let lastQuestion = entries[0];
  for (const entry of entries) {
    const { role } = entry;
    if (!role || role === "ignore" || role === previous) continue;
    if (role === "candidate") {
      if (!previous) return { entry, message: "请先标出面试官的提问，再标回答。" };
    } else {
      if (role === "followup" && previous !== "candidate")
        return { entry, message: "追问只能接在回答之后。" };
      if (role === "interviewer") {
        if (previous === "followup") return { entry: lastQuestion, message: "这条追问缺少回答。" };
        if (++questions > 40) return { entry, message: "每场最多可复盘 40 个主问题。" };
        followups = 0;
      } else if (++followups > 12) {
        return { entry, message: "每个主问题最多可有 12 条追问。" };
      }
      lastQuestion = entry;
    }
    previous = role;
  }
  if (!previous) return { entry: entries[0], message: "至少需要一组完整的问答。" };
  if (previous !== "candidate") return { entry: lastQuestion, message: "这段提问或追问缺少回答。" };
}

const SegmentRow = memo(function SegmentRow({
  segment,
  parts,
  playback,
  listen,
  splitting,
  disabled,
  edit,
  split,
}: {
  segment: Segment;
  parts: Part[];
  playback?: Playback;
  listen: (segment: Segment) => void;
  splitting: boolean;
  disabled: boolean;
  edit: (id: number, parts: Part[]) => void;
  split: (id?: number) => void;
}) {
  const { id, start_seconds, end_seconds, speaker, text } = segment;
  const timed = segmentTimes(segment);
  const playing = playback?.phase === "playing";
  const loading = playback?.phase === "loading";
  const action = loading ? "加载中" : playing ? "暂停" : playback?.phase === "paused" ? "继续" : timed ? "回听" : "试听";
  const trigger = useRef<HTMLButtonElement>(null);
  const chars = useMemo(() => Array.from(text), [text]);
  function close() {
    split();
    trigger.current?.focus();
  }
  function cut(start: number) {
    edit(id, [...parts, { start }].sort((a, b) => a.start - b.start));
    close();
  }
  return (
    <li className={t.segment} id={"segment-" + id}>
      <div className={t.meta}>
        <strong>第 {id} 段</strong>
        {timed && <span>{formatClock(Math.floor(start_seconds))} – {formatClock(Math.floor(end_seconds))}</span>}
        {speaker && <span>{speaker}</span>}
        <button
          className={s.link}
          aria-label={action + (timed ? "第 " + id + " 段" : "完整录音")}
          disabled={disabled || loading}
          onClick={() => listen(segment)}
        >
          {playing ? <Pause size={14} /> : <Headphones size={14} />}
          {action}{!timed && action === "试听" && "完整录音"}
        </button>
        {chars.length > 1 && (
          <button
            ref={trigger}
            className={s.link}
            aria-label={"拆分第 " + id + " 段"}
            aria-expanded={splitting}
            disabled={disabled}
            onClick={() => split(splitting ? undefined : id)}
          >
            <Scissors size={14} />{splitting ? "收起" : "拆分"}
          </button>
        )}
      </div>
      {playback?.error && <p role="status" className={s.warn}>{playback.error}</p>}
      {splitting ? (
        <SegmentSplitter id={id} text={text} cuts={parts.map((p) => p.start)} onCut={cut} onClose={close} />
      ) : parts.map(({ start, role }, index) => {
        const entry = { id, part: parts.length > 1 ? index + 1 : undefined };
        const key = suffix(entry);
        return (
          <div className={t.part} id={"part-" + key} key={start}>
            <div>
              {index > 0 && (
                <button
                  className={s.link}
                  aria-label={"撤销第 " + id + " 段第 " + index + " 处拆分"}
                  disabled={disabled}
                  onClick={() => edit(id, parts.filter((part) => part.start !== start))}
                >
                  <Undo2 size={14} />撤销拆分
                </button>
              )}
              <p id={"line-" + key}>{chars.slice(start, parts[index + 1]?.start).join("")}</p>
            </div>
            <fieldset
              className={t.choices}
              aria-label={description(entry)}
              aria-describedby={"line-" + key}
              disabled={disabled}
            >
              {choices.map(([value, label]) => (
                <label key={value}>
                  <input
                    type="radio"
                    name={"role-" + key}
                    value={value}
                    checked={role === value}
                    onChange={() => edit(id, parts.map((p) => p.start === start ? { start, role: value } : p))}
                  />
                  {label}
                </label>
              ))}
            </fieldset>
          </div>
        );
      })}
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
  const { audio, status, toggle, stop } = useRecordingPlayback(path);
  const { data, error, reload } = useData<Transcript>(path + "/transcript");
  const [edits, setEdits] = useState<Edits>({});
  const [splitting, setSplitting] = useState<number>();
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
  const edit = useCallback((id: number, parts: Part[]) => {
    setEdits((current) => ({ ...current, [id]: parts }));
  }, []);
  const segments = data?.segments ?? [];
  const entries = segments.flatMap(({ id }) => {
    const parts = edits[id] ?? unsplit;
    return parts.map(({ role }, index) => ({
      id,
      role,
      part: parts.length > 1 ? index + 1 : undefined,
      end: parts[index + 1]?.start,
    }));
  });
  const missing = entries.find((entry) => !entry.role);
  const issue = !missing && entries.length ? checkOrder(entries) : undefined;
  const target = missing ?? issue?.entry;
  function locate() {
    if (!target) return;
    const row = document.getElementById("part-" + suffix(target));
    row?.scrollIntoView?.({ block: "center" });
    const radio = row?.querySelector<HTMLInputElement>("input:checked") ?? row?.querySelector("input");
    radio?.focus({ preventScroll: true });
  }
  function canMark({ id, speaker }: Segment, selected: string) {
    const parts = edits[id] ?? unsplit;
    return speaker === selected && parts.length === 1 && !parts[0].role;
  }
  function markSpeaker(speaker: string, role: Role) {
    const next = { ...edits };
    for (const segment of segments) {
      if (canMark(segment, speaker)) next[segment.id] = [{ start: 0, role }];
    }
    setEdits(next);
  }
  function confirm() {
    if (!data || !segments.length || target || locked || splitting) return;
    stop();
    void task.run(async () => {
      try {
        const job = await post<ReviewJob>(path + "/confirm-transcript", {
          job_id: data.job_id,
          assignments: entries.map(({ id, role, end }) => ({ id, role, end })),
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
      <audio ref={audio} preload="none" hidden />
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
              一段内有多人说话时，先用「拆分」分开标记。忽略无关内容后，相邻的相同标记会合并。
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
                          disabled={locked || !!splitting || !segments.some((item) => canMark(item, speaker))}
                          onClick={() => markSpeaker(speaker, role)}
                        >
                          标为{label}
                        </button>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
              <small className="muted">批量标记跳过已拆分的片段。请再逐段检查，可单独改为追问或忽略。</small>
            </details>
          )}
          <ol className={s.rows}>
            {segments.map((segment) => (
              <SegmentRow
                key={segment.id}
                segment={segment}
                playback={status?.id === segment.id ? status : undefined}
                listen={toggle}
                parts={edits[segment.id] ?? unsplit}
                splitting={splitting === segment.id}
                disabled={locked}
                edit={edit}
                split={setSplitting}
              />
            ))}
          </ol>
          <footer className={t.actions}>
            {task.error && <Notice>{task.error}</Notice>}
            <div className="between">
              <div className="row">
                <strong role="status">已标记 {entries.filter(({ role }) => role).length} / {entries.length} 段</strong>
                {!splitting && issue && <span className={s.warn} role="alert">{issue.message}</span>}
                {splitting ? (
                  <button className={s.link} onClick={() => document.getElementById("segment-" + splitting)?.scrollIntoView?.({ block: "center" })}>
                    正在拆分第 {splitting} 段
                  </button>
                ) : target && <button className={s.link} onClick={locate}>定位{description(target)}</button>}
              </div>
              {stale ? (
                <button className="button" onClick={onBack}>查看最新记录</button>
              ) : (
                <button className="button" disabled={task.busy || !!target || !!splitting} onClick={confirm}>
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
