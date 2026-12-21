"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { ChevronLeft, ChevronRight, Plus, Trash2 } from "lucide-react";
import { ApiError } from "@/lib/api";
import { formatShortDate } from "@/lib/format";
import type { ApplicationBoard, ApplicationCard, ScheduleEvent } from "@/lib/types";
import { Dialog, Loading, Notice } from "@/components/kit";
import {
  allCards,
  ConfirmRemoval,
  localInput,
  save,
  Status,
  useAction,
  useResource,
} from "@/components/career/workflow";
import css from "@/components/career/career.module.css";

const types = { interview: "面试", written_test: "笔试 / 测评", result_notice: "结果通知" };
const states: Record<string, string> = { upcoming: "待参加", completed: "已完成", cancelled: "已取消" };
type Slot = { start_at: string; end_at: string };
type Conflict = { conflicting_events: (Slot & { id: string; title: string })[]; next_available: Slot };
type Meeting = Omit<ScheduleEvent, "event_type"> & { event_type: keyof typeof types };
type Draft = Pick<Meeting, "title" | "status" | "event_type" | "application_id" | "location_or_link"> &
  Slot & { id?: string };

function dayKey(date: Date) {
  return localInput(date).slice(0, 10);
}
function offset(day: Date, days: number) {
  return new Date(day.getFullYear(), day.getMonth(), day.getDate() + days);
}
function editDraft(event: Meeting): Draft {
  return { ...event, start_at: localInput(event.start_at), end_at: localInput(event.end_at) };
}
function blank(day: Date, id = ""): Draft {
  const start = offset(day, 0);
  start.setHours(10);
  if (start < new Date() && dayKey(start) === dayKey(new Date())) {
    start.setHours(new Date().getHours() + 1);
  }
  return {
    title: "",
    application_id: id,
    status: "upcoming",
    event_type: "interview",
    location_or_link: "",
    start_at: localInput(start),
    end_at: localInput(new Date(start.getTime() + 3600000)),
  };
}

function Editor({
  initial,
  cards,
  close,
  updated,
  remove,
}: {
  initial: Draft;
  cards: ApplicationCard[];
  close: () => void;
  updated: (date: Date) => void;
  remove: (id: string) => void;
}) {
  const [draft, setDraft] = useState(initial);
  const [conflict, setConflict] = useState<Conflict>();
  const action = useAction();
  function patch(fields: Partial<Draft>) {
    setDraft({ ...draft, ...fields });
    setConflict(undefined);
    action.clear();
  }
  function submit(force = false) {
    void action.run(async () => {
      if (!draft.title.trim()) throw new Error("请填写日程标题");
      if (draft.application_id && !cards.some((card) => card.id === draft.application_id))
        throw new Error("关联投递已不存在，请选择其他投递或独立日程");
      const start = new Date(draft.start_at);
      const end = new Date(draft.end_at);
      if (!(end > start)) throw new Error("结束时间必须晚于开始时间");
      const body = {
        title: draft.title.trim(),
        event_type: draft.event_type,
        status: draft.status,
        application_id: draft.application_id || null,
        location_or_link: draft.location_or_link || null,
        start_at: start.toISOString(),
        end_at: end.toISOString(),
        force_overlap: force,
      };
      try {
        await save(draft.id ? "/schedules/" + draft.id : "/schedules", draft.id ? "PATCH" : "POST", body);
        updated(start);
      } catch (error) {
        if (error instanceof ApiError && error.status === 409 && error.code === 40901 && error.data) {
          setConflict(error.data as Conflict);
        } else throw error;
      }
    });
  }
  return (
    <Dialog title={draft.id ? "编辑日程" : "安排日程"} onClose={() => !action.busy && close()}>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <label className="field">
          标题
          <input
            required
            maxLength={160}
            data-initial-focus
            value={draft.title}
            onChange={(e) => patch({ title: e.target.value })}
            placeholder="例如 技术一面"
          />
        </label>
        <label className="field">
          关联投递
          <select
            value={draft.application_id ?? ""}
            onChange={(e) => patch({ application_id: e.target.value })}
          >
            {draft.application_id && !cards.some((card) => card.id === draft.application_id) && (
              <option value={draft.application_id}>投递已不存在，请重新选择</option>
            )}
            <option value="">独立日程</option>
            {cards.map((card) => (
              <option key={card.id} value={card.id}>
                {card.company} · {card.title}
              </option>
            ))}
          </select>
        </label>
        <div className={css.grid}>
          <label className="field">
            类型
            <select
              value={draft.event_type}
              onChange={(e) => patch({ event_type: e.target.value as Draft["event_type"] })}
            >
              {Object.entries(types).map(([k, v]) => (
                <option value={k} key={k}>
                  {v}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            状态
            <select value={draft.status} onChange={(e) => patch({ status: e.target.value })}>
              {Object.entries(states).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            开始时间
            <input
              required
              type="datetime-local"
              value={draft.start_at}
              onChange={(e) => {
                const start_at = e.target.value;
                const duration = Date.parse(draft.end_at) - Date.parse(draft.start_at);
                patch(
                  start_at && duration > 0
                    ? { start_at, end_at: localInput(new Date(Date.parse(start_at) + duration)) }
                    : { start_at },
                );
              }}
            />
          </label>
          <label className="field">
            结束时间
            <input
              required
              type="datetime-local"
              value={draft.end_at}
              onChange={(e) => patch({ end_at: e.target.value })}
            />
          </label>
        </div>
        <label className="field">
          地点或会议链接
          <input
            maxLength={1000}
            value={draft.location_or_link ?? ""}
            onChange={(e) => patch({ location_or_link: e.target.value })}
          />
        </label>
        {action.error && <Notice>{action.error}</Notice>}
        {conflict && (
          <div role="alert" className={css.warning}>
            <strong>时间冲突</strong>
            {conflict.conflicting_events.map((event) => (
              <p key={event.id}>
                {event.title} · {formatShortDate(event.start_at)} 至 {formatShortDate(event.end_at)}
              </p>
            ))}
            <div className="row">
              <button
                className="button secondary"
                type="button"
                onClick={() =>
                  patch({
                    start_at: localInput(conflict.next_available.start_at),
                    end_at: localInput(conflict.next_available.end_at),
                  })
                }
              >
                改到 {formatShortDate(conflict.next_available.start_at)}
              </button>
              <button
                className="button ghost"
                type="button"
                onClick={() => submit(true)}
                disabled={action.busy}
              >
                仍按原时间保存
              </button>
            </div>
          </div>
        )}
        <div className={css.actions}>
          {draft.id && (
            <button
              className="button ghost"
              type="button"
              onClick={() => remove(draft.id!)}
              disabled={action.busy}
            >
              <Trash2 size={16} />
              删除日程
            </button>
          )}
          <button className="button" disabled={action.busy || !!conflict}>
            {action.busy ? "保存中…" : "保存日程"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

export default function SchedulePage() {
  return (
    <Suspense fallback={<Loading />}>
      <Calendar />
    </Suspense>
  );
}

function Calendar() {
  const query = useSearchParams();
  const eventId = query.get("event_id");
  const applicationId = query.get("application_id");
  const [cursor, setCursor] = useState(() => new Date());
  const [week, setWeek] = useState(false);
  const [draft, setDraft] = useState<Draft>();
  const [removing, setRemoving] = useState<string>();
  const [status, setStatus] = useState("");
  const board = useResource<ApplicationBoard>("/applications/board");
  const cards = allCards(board.data);
  const first = new Date(cursor.getFullYear(), cursor.getMonth(), 1);
  const anchor = week ? cursor : first;
  const start = offset(anchor, -((anchor.getDay() + 6) % 7));
  const days = Array.from({ length: week ? 7 : 42 }, (_, i) => offset(start, i));
  const end = offset(start, days.length);
  const params = new URLSearchParams({ from: start.toISOString(), to: end.toISOString() });
  const [now, setNow] = useState<Date>();
  const [targetId, setTargetId] = useState<string>();
  const target = useResource<Meeting>(
    targetId && /^[\w-]+$/.test(targetId) ? "/schedules/" + targetId : null,
  );
  const linkedEvent = !target.pending && targetId === eventId && target.data?.id === targetId
    ? target.data : undefined;
  const locating = target.pending || !!linkedEvent;
  const events = useResource<Meeting[]>(now && !locating ? "/schedules?" + params : null);
  const within = (day: Date) =>
    events.data?.filter(
      (item) => new Date(item.start_at) < offset(day, 1) && new Date(item.end_at) > offset(day, 0),
    ) ?? [];
  const [selected, setSelected] = useState(false);
  const upcoming = (events.data ?? []).filter((event) => {
    const begins = new Date(event.start_at);
    return (
      week ||
      (begins < new Date(cursor.getFullYear(), cursor.getMonth() + 1, 1) &&
        new Date(event.end_at) > first)
    );
  });
  const visible = selected ? within(cursor) : upcoming;
  useEffect(() => {
    setNow(new Date());
    setRemoving(undefined);
    setDraft(eventId === null && applicationId ? blank(new Date(), applicationId) : undefined);
    setTargetId(eventId ?? undefined);
    if (eventId !== null || applicationId) setStatus("");
    if (eventId !== null) target.reload();
  }, [eventId, applicationId]);
  useEffect(() => {
    if (!linkedEvent) return;
    setCursor(new Date(linkedEvent.start_at));
    setSelected(true);
    setDraft(editDraft(linkedEvent));
    setTargetId(undefined);
  }, [linkedEvent]);
  function closeEditor() {
    const url = new URL(window.location.href);
    // A save can finish after the user has navigated to a different event.
    if (url.searchParams.get("event_id") !== eventId ||
        url.searchParams.get("application_id") !== applicationId) return false;
    if (eventId !== null || applicationId !== null) {
      url.searchParams.delete("event_id");
      url.searchParams.delete("application_id");
      window.history.replaceState(null, "", url);
    }
    setDraft(undefined);
    setRemoving(undefined);
    return true;
  }
  function shift(delta: number) {
    setSelected(false);
    setCursor(
      week ? offset(cursor, delta * 7) : new Date(cursor.getFullYear(), cursor.getMonth() + delta, 1),
    );
  }
  return (
    <div className="page">
      <header className="heading">
        <h1>面试日程</h1>
        <button
          className="button"
          disabled={!!board.error || locating}
          onClick={() => setDraft(blank(cursor))}
        >
          <Plus size={17} />
          安排日程
        </button>
      </header>
      {locating && <Loading />}
      {targetId !== undefined && !locating && (
        <Notice retry={target.error ? target.reload : undefined}>
          {target.error || "日程链接无效，无法打开这场面试。"}
        </Notice>
      )}
      {board.error && <Notice retry={board.reload}>{board.error}</Notice>}
      {events.error && <Notice retry={events.reload}>{events.error}</Notice>}
      <Status text={status} />
      {now && (
        <div className={css.agenda}>
          <section className="panel stack">
            <div className="row between">
              <h2>
                {cursor.getFullYear()} 年 {cursor.getMonth() + 1} 月
              </h2>
              <div className="row">
                <div className={"tabs " + css.modes} role="group" aria-label="日历视图">
                  <button
                    aria-pressed={!week}
                    onClick={() => {
                      setWeek(false);
                      setSelected(false);
                    }}
                  >
                    月
                  </button>
                  <button
                    aria-pressed={week}
                    onClick={() => {
                      setWeek(true);
                      setSelected(false);
                    }}
                  >
                    周
                  </button>
                </div>
                <button className="button ghost" aria-label="上一期" onClick={() => shift(-1)}>
                  <ChevronLeft size={17} />
                </button>
                <button
                  className="button secondary"
                  onClick={() => {
                    setCursor(new Date());
                    setSelected(true);
                  }}
                >
                  今天
                </button>
                <button className="button ghost" aria-label="下一期" onClick={() => shift(1)}>
                  <ChevronRight size={17} />
                </button>
              </div>
            </div>
            <div className={css.calendar}>
              {"一二三四五六日".split("").map((label) => (
                <span key={label}>{label}</span>
              ))}
              {days.map((day) => {
                const items = within(day);
                return (
                  <button
                    key={dayKey(day)}
                    data-out={!week && day.getMonth() !== cursor.getMonth()}
                    aria-current={dayKey(day) === dayKey(now) ? "date" : undefined}
                    aria-pressed={selected && dayKey(day) === dayKey(cursor)}
                    onClick={() => {
                      setCursor(day);
                      setSelected(true);
                    }}
                    aria-label={dayKey(day) + "，" + items.length + " 项日程"}
                  >
                    <strong>{day.getDate()}</strong>
                    <span>
                      {items.slice(0, 4).map((event) => (
                        <i key={event.id} data-kind={event.event_type} data-state={event.status} />
                      ))}
                    </span>
                  </button>
                );
              })}
            </div>
            <div className={css.legend}>
              {Object.entries(types).map(([k, label]) => (
                <span key={k}>
                  <i data-kind={k} />
                  {label}
                </span>
              ))}
            </div>
          </section>
          <section className="stack">
            <div className="row between">
              <h2>
                {selected
                  ? cursor.getMonth() + 1 + " 月 " + cursor.getDate() + " 日"
                  : week
                    ? "本周安排"
                    : "本月安排"}
              </h2>
              {selected && (
                <button className="button ghost" onClick={() => setSelected(false)}>
                  查看全部
                </button>
              )}
            </div>
            {events.pending && !events.data && <Loading />}
            {events.data && !visible.length && (
              <div className={"panel empty " + css.empty}>
                <p>这段时间没有安排</p>
                <button
                  className="button secondary"
                  disabled={!!board.error}
                  onClick={() => setDraft(blank(cursor))}
                >
                  新建日程
                </button>
              </div>
            )}
            {visible.map((event) => (
              <article
                key={event.id}
                className={css.meeting}
                data-kind={event.event_type}
                data-state={event.status}
              >
                <button disabled={!!board.error} onClick={() => setDraft(editDraft(event))}>
                  <small>
                    {types[event.event_type]} · {states[event.status]}
                  </small>
                  <strong>{event.title}</strong>
                  <span>
                    {formatShortDate(event.start_at)} 至 {formatShortDate(event.end_at)}
                  </span>
                  {event.company && (
                    <small>
                      {event.company} · {event.job_title}
                    </small>
                  )}
                  {event.location_or_link && <small>{event.location_or_link}</small>}
                </button>
                <div className="row">
                  {event.application_id && (
                    <Link href={"/sprint/" + event.application_id}>
                      {event.has_sprint_pack ? "查看冲刺包" : "准备冲刺包"}
                    </Link>
                  )}
                  {event.application_id &&
                    event.event_type === "interview" &&
                    event.status === "upcoming" && (
                      <Link href={"/interviews?application_id=" + event.application_id}>模拟面试</Link>
                    )}
                  {event.location_or_link && /^https?:\/\//i.test(event.location_or_link) && (
                    <a href={event.location_or_link} target="_blank" rel="noreferrer">
                      打开会议
                    </a>
                  )}
                </div>
              </article>
            ))}
          </section>
        </div>
      )}
      {draft && board.data && (
        <Editor
          key={draft.id ?? "new"}
          initial={draft}
          cards={cards}
          close={closeEditor}
          remove={setRemoving}
          updated={(startDate) => {
            if (!closeEditor()) return;
            setCursor(startDate);
            setSelected(true);
            setStatus("日程已保存");
            events.reload();
          }}
        />
      )}
      {draft && board.pending && <Loading />}
      {removing && (
        <ConfirmRemoval
          title="删除日程？"
          detail="删除后无法恢复，关联的投递记录仍会保留。"
          close={() => setRemoving(undefined)}
          remove={async () => {
            await save("/schedules/" + removing, "DELETE");
            if (!closeEditor()) return;
            events.reload();
            setStatus("日程已删除");
          }}
        />
      )}
    </div>
  );
}
