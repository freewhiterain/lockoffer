"use client";

import { AlertTriangle, ArrowLeft, ArrowRight, CalendarDays, CalendarPlus, ChevronLeft, ChevronRight, Clock3, Edit3, LoaderCircle, MapPin, Trash2, X } from "lucide-react";
import { useRouter } from "next/navigation";
import React, { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";

import { ApiError, apiRequest } from "@/lib/api";
import { loadAuthSession } from "@/lib/auth";

interface ScheduleEvent {
  id: string;
  application_id: string | null;
  title: string;
  event_type: "written_test" | "interview" | "result_notice";
  start_at: string;
  end_at: string;
  location_or_link: string | null;
  status: "upcoming" | "completed" | "cancelled";
  company: string | null;
  job_title: string | null;
  has_sprint_pack: boolean;
}

interface ScheduleForm {
  application_id: string | null;
  title: string;
  event_type: ScheduleEvent["event_type"];
  start_at: string;
  end_at: string;
  location_or_link: string;
  status: ScheduleEvent["status"];
}

interface ConflictEvent {
  id: string;
  title: string;
  start_at: string;
  end_at: string;
}

interface PendingSave {
  path: string;
  method: "POST" | "PATCH";
  body: Record<string, unknown>;
}

const WEEKDAYS = ["日", "一", "二", "三", "四", "五", "六"];

function localDateTime(value: Date): string {
  const local = new Date(value.getTime() - value.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 16);
}

function defaultForm(applicationId: string | null = null): ScheduleForm {
  const start = new Date(Date.now() + 60 * 60_000);
  start.setSeconds(0, 0);
  const end = new Date(start.getTime() + 60 * 60_000);
  return {
    application_id: applicationId,
    title: "",
    event_type: "interview",
    start_at: localDateTime(start),
    end_at: localDateTime(end),
    location_or_link: "",
    status: "upcoming",
  };
}

function weekStart(date: Date): Date {
  const start = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  start.setDate(start.getDate() - start.getDay());
  return start;
}

function addDays(date: Date, days: number): Date {
  const next = new Date(date);
  next.setDate(next.getDate() + days);
  return next;
}

function startOfDay(date: Date): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate());
}

function sameDay(left: Date, right: Date): boolean {
  return left.getFullYear() === right.getFullYear()
    && left.getMonth() === right.getMonth()
    && left.getDate() === right.getDate();
}

function formatTime(value: string): string {
  return new Intl.DateTimeFormat("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false }).format(new Date(value));
}

function formatEventRange(event: ConflictEvent): string {
  return `${formatTime(event.start_at)}–${formatTime(event.end_at)}`;
}

export default function SchedulePage() {
  const router = useRouter();
  const [token, setToken] = useState<string | null>(null);
  const [view, setView] = useState<"month" | "week">("month");
  const [anchorDate, setAnchorDate] = useState(() => new Date());
  const [events, setEvents] = useState<ScheduleEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [editorOpen, setEditorOpen] = useState(false);
  const [editingEvent, setEditingEvent] = useState<ScheduleEvent | null>(null);
  const [selectedEvent, setSelectedEvent] = useState<ScheduleEvent | null>(null);
  const [form, setForm] = useState<ScheduleForm>(() => defaultForm());
  const [conflictEvent, setConflictEvent] = useState<ConflictEvent | null>(null);
  const [pendingSave, setPendingSave] = useState<PendingSave | null>(null);

  const visibleStart = useMemo(() => view === "month"
    ? weekStart(new Date(anchorDate.getFullYear(), anchorDate.getMonth(), 1))
    : weekStart(anchorDate), [anchorDate, view]);
  const dayCount = view === "month" ? 42 : 7;
  const days = useMemo(() => Array.from({ length: dayCount }, (_, index) => addDays(visibleStart, index)), [dayCount, visibleStart]);
  const visibleEnd = useMemo(() => addDays(visibleStart, dayCount), [dayCount, visibleStart]);
  const periodTitle = view === "month"
    ? new Intl.DateTimeFormat("zh-CN", { year: "numeric", month: "long" }).format(anchorDate)
    : `${new Intl.DateTimeFormat("zh-CN", { month: "long", day: "numeric" }).format(visibleStart)} – ${new Intl.DateTimeFormat("zh-CN", { month: "long", day: "numeric" }).format(addDays(visibleStart, 6))}`;

  const loadSchedules = useCallback(async (accessToken: string, start: Date, end: Date) => {
    setLoading(true);
    const params = new URLSearchParams({ from: start.toISOString(), to: end.toISOString() });
    try {
      setEvents(await apiRequest<ScheduleEvent[]>(`/schedules?${params}`, { accessToken }));
      setError(null);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "日程读取失败，请稍后重试");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const session = loadAuthSession();
    if (!session) {
      router.replace("/login");
      setLoading(false);
      return;
    }
    setToken(session.access_token);
  }, [router]);

  useEffect(() => {
    if (token) void loadSchedules(token, visibleStart, visibleEnd);
  }, [loadSchedules, token, visibleEnd, visibleStart]);

  useEffect(() => {
    const applicationId = new URLSearchParams(window.location.search).get("application_id");
    if (applicationId) {
      setForm((current) => ({ ...current, application_id: applicationId }));
      setEditorOpen(true);
    }
  }, []);

  function openCreate(date?: Date) {
    const next = defaultForm(new URLSearchParams(window.location.search).get("application_id"));
    if (date) {
      const start = new Date(date.getFullYear(), date.getMonth(), date.getDate(), 9, 0);
      const end = new Date(start.getTime() + 60 * 60_000);
      next.start_at = localDateTime(start);
      next.end_at = localDateTime(end);
    }
    setEditingEvent(null);
    setForm(next);
    setEditorOpen(true);
  }

  function openEdit(event: ScheduleEvent) {
    setSelectedEvent(null);
    setEditingEvent(event);
    setForm({
      application_id: event.application_id,
      title: event.title,
      event_type: event.event_type,
      start_at: localDateTime(new Date(event.start_at)),
      end_at: localDateTime(new Date(event.end_at)),
      location_or_link: event.location_or_link ?? "",
      status: event.status,
    });
    setEditorOpen(true);
  }

  async function persist(payload: PendingSave, forceOverlap = false) {
    if (!token || busy) return;
    setBusy(true);
    setError(null);
    try {
      await apiRequest<ScheduleEvent>(payload.path, {
        method: payload.method,
        accessToken: token,
        body: JSON.stringify({ ...payload.body, force_overlap: forceOverlap }),
      });
      setConflictEvent(null);
      setPendingSave(null);
      setEditorOpen(false);
      setEditingEvent(null);
      setForm(defaultForm());
      await loadSchedules(token, visibleStart, visibleEnd);
    } catch (cause) {
      if (cause instanceof ApiError && cause.code === 40901) {
        const data = cause.data as { conflicting_event?: ConflictEvent } | null;
        if (data?.conflicting_event) {
          setConflictEvent(data.conflicting_event);
          setPendingSave(payload);
          return;
        }
      }
      setError(cause instanceof ApiError ? cause.message : "保存日程失败，请重试");
    } finally {
      setBusy(false);
    }
  }

  function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const body: Record<string, unknown> = {
      application_id: form.application_id,
      title: form.title.trim(),
      event_type: form.event_type,
      start_at: new Date(form.start_at).toISOString(),
      end_at: new Date(form.end_at).toISOString(),
      location_or_link: form.location_or_link.trim() || null,
      status: form.status,
    };
    void persist({ path: editingEvent ? `/schedules/${editingEvent.id}` : "/schedules", method: editingEvent ? "PATCH" : "POST", body });
  }

  function updatePeriod(direction: -1 | 1) {
    setAnchorDate((current) => {
      if (view === "month") return new Date(current.getFullYear(), current.getMonth() + direction, 1);
      return addDays(current, direction * 7);
    });
  }

  async function deleteSelected() {
    if (!token || !selectedEvent) return;
    setBusy(true);
    try {
      await apiRequest(`/schedules/${selectedEvent.id}`, { method: "DELETE", accessToken: token });
      setSelectedEvent(null);
      await loadSchedules(token, visibleStart, visibleEnd);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "删除日程失败");
    } finally {
      setBusy(false);
    }
  }

  const titleText = view === "month"
    ? `${anchorDate.getFullYear()} 年 ${anchorDate.getMonth() + 1} 月`
    : `${visibleStart.getFullYear()} 年 第 ${Math.ceil(((visibleStart.getTime() - new Date(visibleStart.getFullYear(), 0, 1).getTime()) / 86_400_000 + 1) / 7)} 周`;

  return (
    <div className="career-page schedule-page">
      <header className="career-page-heading">
        <div><p className="workspace-eyebrow">INTERVIEW CALENDAR / 03</p><h1>面试日程</h1><p>把时间留给关键准备，提前看见每个冲刺节点。</p></div>
        <button className="button button-primary schedule-add-button" onClick={() => openCreate()} type="button"><CalendarPlus size={15} />新增日程</button>
      </header>

      <section className="schedule-calendar-panel">
        <header className="schedule-calendar-toolbar">
          <div className="schedule-period-controls"><button aria-label="上一个时间段" onClick={() => updatePeriod(-1)} type="button"><ChevronLeft size={16} /></button><button aria-label="回到今天" className="schedule-today-button" onClick={() => setAnchorDate(new Date())} type="button">今天</button><button aria-label="下一个时间段" onClick={() => updatePeriod(1)} type="button"><ChevronRight size={16} /></button><h2>{titleText}</h2></div>
          <div aria-label="日历视图" className="schedule-view-switch" role="group"><button aria-pressed={view === "month"} className={view === "month" ? "is-active" : ""} onClick={() => setView("month")} type="button">月视图</button><button aria-pressed={view === "week"} className={view === "week" ? "is-active" : ""} onClick={() => setView("week")} type="button">周视图</button></div>
        </header>
        <div aria-label={view === "month" ? "月视图日历" : "周视图日历"} className={`schedule-grid ${view === "week" ? "is-week-view" : "is-month-view"}`} role="grid">
          <div className="schedule-weekdays" role="row">{WEEKDAYS.map((weekday) => <div key={weekday} role="columnheader">周{weekday}</div>)}</div>
          <div className="schedule-days">
            {days.map((date) => {
              const dayEvents = events.filter((item) => sameDay(new Date(item.start_at), date));
              const outsideMonth = view === "month" && date.getMonth() !== anchorDate.getMonth();
              const today = sameDay(date, new Date());
              return <div aria-label={`${date.getMonth() + 1} 月 ${date.getDate()} 日`} aria-selected={today} className={`schedule-day-cell${outsideMonth ? " is-outside-month" : ""}${today ? " is-today" : ""}`} key={date.toISOString()} role="gridcell">
                <button aria-label={`在 ${date.getMonth() + 1} 月 ${date.getDate()} 日新增日程`} className="schedule-day-number" onClick={() => openCreate(date)} type="button"><span>{date.getDate()}</span>{today && <i>今</i>}</button>
                <div className="schedule-day-events">{dayEvents.slice(0, view === "month" ? 3 : 8).map((item) => <ScheduleEventChip event={item} key={item.id} onClick={() => setSelectedEvent(item)} />)}{dayEvents.length > (view === "month" ? 3 : 8) && <small>+{dayEvents.length - (view === "month" ? 3 : 8)} 更多</small>}</div>
              </div>;
            })}
          </div>
          {loading && <div className="schedule-loading" role="status"><LoaderCircle className="career-spinner" size={15} />同步日程…</div>}
          {!loading && events.length === 0 && <p className="schedule-empty-note">这个时间段还没有安排，点击日期或「新增日程」开始规划。</p>}
        </div>
        <footer className="schedule-calendar-legend"><span><i className="event-type-written" />笔试 / 测评</span><span><i className="event-type-interview" />面试</span><span><i className="event-type-result" />结果节点</span><button onClick={() => setAnchorDate(new Date())} type="button"><CalendarDays size={13} />回到今天</button></footer>
      </section>

      {error && <p className="career-error" role="alert">{error}</p>}

      {editorOpen && <div className="career-modal-backdrop" onClick={() => setEditorOpen(false)}>
        <section aria-label={editingEvent ? "编辑日程" : "新增日程表单"} aria-modal="true" className="schedule-editor-modal" onClick={(event) => event.stopPropagation()} role="dialog">
          <header><div><p className="workspace-eyebrow">PLAN THE NEXT STEP</p><h2>{editingEvent ? "编辑日程" : "新增日程"}</h2></div><button aria-label="关闭日程表单" onClick={() => setEditorOpen(false)} type="button"><X size={16} /></button></header>
          <form onSubmit={handleSave}>
            <label>日程标题<input aria-label="日程标题" onChange={(event) => setForm({ ...form, title: event.target.value })} required value={form.title} /></label>
            <div className="schedule-form-grid"><label>日程类型<select aria-label="日程类型" onChange={(event) => setForm({ ...form, event_type: event.target.value as ScheduleEvent["event_type"] })} value={form.event_type}><option value="interview">面试</option><option value="written_test">笔试 / 测评</option><option value="result_notice">结果节点</option></select></label><label>状态<select aria-label="日程状态" onChange={(event) => setForm({ ...form, status: event.target.value as ScheduleEvent["status"] })} value={form.status}><option value="upcoming">待进行</option><option value="completed">已完成</option><option value="cancelled">已取消</option></select></label></div>
            <div className="schedule-form-grid"><label>开始时间<input aria-label="开始时间" onChange={(event) => setForm({ ...form, start_at: event.target.value })} required type="datetime-local" value={form.start_at} /></label><label>结束时间<input aria-label="结束时间" onChange={(event) => setForm({ ...form, end_at: event.target.value })} required type="datetime-local" value={form.end_at} /></label></div>
            <label>地点 / 会议链接<input aria-label="地点或会议链接" onChange={(event) => setForm({ ...form, location_or_link: event.target.value })} placeholder="可选" value={form.location_or_link} /></label>
            <div className="schedule-editor-actions"><button className="button button-secondary" onClick={() => setEditorOpen(false)} type="button">取消</button><button className="button button-primary" disabled={busy} type="submit">{busy ? "保存中…" : "保存日程"}</button></div>
          </form>
        </section>
      </div>}

      {selectedEvent && <div className="career-modal-backdrop" onClick={() => setSelectedEvent(null)}>
        <section aria-label="日程详情" aria-modal="true" className="schedule-detail-modal" onClick={(event) => event.stopPropagation()} role="dialog">
          <header><span className={`schedule-detail-type ${selectedEvent.event_type}`} /> <button aria-label="关闭日程详情" onClick={() => setSelectedEvent(null)} type="button"><X size={16} /></button></header>
          <p className="workspace-eyebrow">{selectedEvent.company ?? "面试日程"}{selectedEvent.job_title ? ` · ${selectedEvent.job_title}` : ""}</p><h2>{selectedEvent.title}</h2>
          <p className="schedule-detail-time"><Clock3 size={14} />{new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" }).format(new Date(selectedEvent.start_at))} – {formatTime(selectedEvent.end_at)}</p>
          {selectedEvent.location_or_link && <p className="schedule-detail-time"><MapPin size={14} />{selectedEvent.location_or_link}</p>}
          {selectedEvent.event_type === "interview" && new Date(selectedEvent.start_at).getTime() - Date.now() <= 72 * 3_600_000 && new Date(selectedEvent.start_at).getTime() >= Date.now() && <div className="schedule-detail-quick-actions"><button onClick={() => router.push(selectedEvent.application_id ? `/sprint/${selectedEvent.application_id}` : "/sprint")} type="button">打开面试前 48 小时突击包</button><button onClick={() => router.push(`/interviews?application_id=${selectedEvent.application_id ?? ""}`)} type="button">开一场临考冲刺模拟面</button></div>}
          <footer><button aria-label="删除日程" className="schedule-delete-button" disabled={busy} onClick={() => void deleteSelected()} type="button"><Trash2 size={14} />删除</button><button className="button button-primary" onClick={() => openEdit(selectedEvent)} type="button"><Edit3 size={14} />编辑日程</button></footer>
        </section>
      </div>}

      {conflictEvent && <div className="career-modal-backdrop schedule-conflict-layer" onClick={() => setConflictEvent(null)}>
        <section aria-label="日程冲突" aria-modal="true" className="schedule-conflict-modal" onClick={(event) => event.stopPropagation()} role="dialog">
          <span className="schedule-conflict-icon"><AlertTriangle size={20} /></span><p className="workspace-eyebrow">TIME CONFLICT</p><h2>这段时间已有安排</h2>
          <p className="schedule-conflict-message">与《{conflictEvent.title} {formatEventRange(conflictEvent)}》时间冲突</p>
          <div className="schedule-conflict-actions"><button className="button button-secondary" onClick={() => { setConflictEvent(null); setPendingSave(null); }} type="button"><ArrowLeft size={14} />修改时间</button><button className="button button-danger" disabled={busy || !pendingSave} onClick={() => pendingSave && void persist(pendingSave, true)} type="button">仍要强行添加</button></div>
        </section>
      </div>}
    </div>
  );
}

function ScheduleEventChip({ event, onClick }: { event: ScheduleEvent; onClick: () => void }) {
  return <button className={`schedule-event-chip ${event.event_type}`} onClick={onClick} title={event.title} type="button"><span>{formatTime(event.start_at)}</span>{event.title}</button>;
}
