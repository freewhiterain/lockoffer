"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { ApiError, apiRequest } from "@/lib/api";
import { Button, EmptyState, Spinner, StatusAlert } from "@/components/ui/Primitives";
import AppSelect from "@/components/ui/AppSelect";
import Modal from "@/components/ui/Modal";
import type { ApplicationBoard, ScheduleEvent } from "@/lib/types";
import { CalendarDays, ChevronLeft, ChevronRight, Clock3, MapPin, Plus, Trash2 } from "lucide-react";

type Draft = { id?: string; application_id: string; title: string; event_type: ScheduleEvent["event_type"]; start_at: string; end_at: string; location_or_link: string };
const TYPES = [{ value: "interview", label: "面试" }, { value: "written_test", label: "笔试 / 测评" }, { value: "deadline", label: "截止 / 结果" }, { value: "other", label: "其他" }];
const blankDraft = (applicationId = ""): Draft => ({ application_id: applicationId, title: "", event_type: "interview", start_at: "", end_at: "", location_or_link: "" });
const pad = (value: number) => String(value).padStart(2, "0");
const localInput = (date: Date) => `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
const dateKey = (date: Date) => `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
const titleDate = (date: Date) => new Intl.DateTimeFormat("zh-CN", { year: "numeric", month: "long" }).format(date);
const EVENT_TONE: Record<ScheduleEvent["event_type"], string> = { interview: "border-teal-200 bg-teal-50 text-teal-900", written_test: "border-amber-200 bg-amber-50 text-amber-900", deadline: "border-emerald-200 bg-emerald-50 text-emerald-900", other: "border-slate-200 bg-slate-100 text-slate-700" };
const EVENT_LABEL: Record<ScheduleEvent["event_type"], string> = { interview: "面试", written_test: "笔试 / 测评", deadline: "截止 / 结果", other: "其他" };
const weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"];

export default function SchedulePage() {
  const [cursor, setCursor] = useState(() => new Date());
  const [view, setView] = useState<"month" | "week">("month");
  const [events, setEvents] = useState<ScheduleEvent[]>([]);
  const [applications, setApplications] = useState<ApplicationBoard["columns"][number]["items"]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [selected, setSelected] = useState<ScheduleEvent | null>(null);
  const [busy, setBusy] = useState(false);
  const [conflict, setConflict] = useState<{ data: unknown; payload: Draft } | null>(null);

  const bounds = useMemo(() => {
    const start = new Date(cursor.getFullYear(), cursor.getMonth(), 1);
    const mondayOffset = (start.getDay() + 6) % 7;
    start.setDate(start.getDate() - mondayOffset);
    const end = new Date(start); end.setDate(end.getDate() + 41); end.setHours(23, 59, 59, 999);
    if (view === "week") {
      const weekStart = new Date(cursor); weekStart.setDate(cursor.getDate() - ((cursor.getDay() + 6) % 7)); weekStart.setHours(0, 0, 0, 0);
      const weekEnd = new Date(weekStart); weekEnd.setDate(weekEnd.getDate() + 6); weekEnd.setHours(23, 59, 59, 999);
      return { from: weekStart, to: weekEnd };
    }
    return { from: start, to: end };
  }, [cursor, view]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [schedulePayload, board] = await Promise.all([
        apiRequest<ScheduleEvent[]>(`/schedules?from=${encodeURIComponent(bounds.from.toISOString())}&to=${encodeURIComponent(bounds.to.toISOString())}`),
        apiRequest<ApplicationBoard>("/applications/board"),
      ]);
      setEvents(Array.isArray(schedulePayload) ? schedulePayload : []);
      setApplications(board.columns.flatMap((column) => column.items)); setError("");
    } catch (err) { setError(err instanceof Error ? err.message : "日程暂时无法加载"); }
    finally { setLoading(false); }
  }, [bounds]);
  useEffect(() => { void load(); }, [load]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const applicationId = params.get("application_id");
    if (!applicationId) return;
    const start = new Date(); start.setMinutes(0, 0, 0); start.setHours(start.getHours() + 1);
    const end = new Date(start); end.setHours(end.getHours() + 1);
    setDraft({ ...blankDraft(applicationId), title: "面试安排", start_at: localInput(start), end_at: localInput(end) });
  }, []);

  const monthDays = useMemo(() => Array.from({ length: 42 }, (_, index) => { const date = new Date(bounds.from); date.setDate(date.getDate() + index); return date; }), [bounds.from]);
  const visibleDays = view === "month" ? monthDays : Array.from({ length: 7 }, (_, index) => { const date = new Date(bounds.from); date.setDate(date.getDate() + index); return date; });
  const eventsFor = (date: Date) => events.filter((event) => dateKey(new Date(event.start_at)) === dateKey(date)).sort((a, b) => a.start_at.localeCompare(b.start_at));
  const go = (delta: number) => setCursor((current) => { const next = new Date(current); if (view === "month") next.setMonth(next.getMonth() + delta); else next.setDate(next.getDate() + delta * 7); return next; });
  const openEdit = (event: ScheduleEvent) => { setSelected(event); setDraft({ id: event.id, application_id: event.application_id ?? "", title: event.title, event_type: event.event_type, start_at: localInput(new Date(event.start_at)), end_at: localInput(new Date(event.end_at)), location_or_link: event.location_or_link ?? "" }); };

  async function save(payload: Draft, force = false) {
    if (!payload.title.trim() || !payload.start_at || !payload.end_at) return;
    const body = { application_id: payload.application_id || null, title: payload.title, event_type: payload.event_type, start_at: new Date(payload.start_at).toISOString(), end_at: new Date(payload.end_at).toISOString(), location_or_link: payload.location_or_link || null, ...(force ? { force_overlap: true } : {}) };
    setBusy(true); setError("");
    try {
      await apiRequest(payload.id ? `/schedules/${payload.id}` : "/schedules", { method: payload.id ? "PATCH" : "POST", body: JSON.stringify(body) });
      setDraft(null); setSelected(null); setConflict(null); await load();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) setConflict({ data: err.data, payload });
      else setError(err instanceof Error ? err.message : "保存日程失败");
    } finally { setBusy(false); }
  }

  async function remove(event: ScheduleEvent) {
    setBusy(true);
    try { await apiRequest(`/schedules/${event.id}`, { method: "DELETE" }); setSelected(null); setDraft(null); await load(); }
    catch (err) { setError(err instanceof Error ? err.message : "删除日程失败"); }
    finally { setBusy(false); }
  }

  const conflictEvent = (conflict?.data && typeof conflict.data === "object" ? conflict.data as Record<string, unknown> : {}) as Record<string, unknown>;
  const conflicting = (conflictEvent.conflict ?? conflictEvent.event ?? conflictEvent.conflicting_event) as Partial<ScheduleEvent> | undefined;
  const appOptions = [{ value: "", label: "不关联投递" }, ...applications.map((app) => ({ value: app.id, label: `${app.company} · ${app.title}` }))];

  return <main className="mx-auto max-w-[1440px] space-y-5 px-4 py-6 sm:px-6 lg:px-8">
    <header className="flex flex-wrap items-end justify-between gap-4"><div><p className="text-sm font-medium text-teal-700">关键节点，一目了然</p><h1 className="mt-1 text-3xl font-semibold tracking-tight text-slate-950">面试日程</h1></div><Button onClick={() => { setSelected(null); setDraft(blankDraft()); }} variant="brand"><Plus size={16}/>新增日程</Button></header>
    {error && <StatusAlert>{error}</StatusAlert>}
    <section className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-3 sm:px-4"><div className="flex items-center gap-1"><Button aria-label="上一个" onClick={() => go(-1)} size="sm" variant="ghost"><ChevronLeft size={17}/></Button><Button onClick={() => setCursor(new Date())} size="sm" variant="secondary">今天</Button><Button aria-label="下一个" onClick={() => go(1)} size="sm" variant="ghost"><ChevronRight size={17}/></Button><h2 className="ml-2 text-base font-semibold text-slate-900">{view === "month" ? titleDate(cursor) : `${new Intl.DateTimeFormat("zh-CN", { month: "long", day: "numeric" }).format(bounds.from)} – ${new Intl.DateTimeFormat("zh-CN", { month: "long", day: "numeric" }).format(bounds.to)}`}</h2></div><div className="inline-flex rounded-xl bg-slate-100 p-1" role="tablist" aria-label="日程视图">{[{ id: "month", label: "月视图" }, { id: "week", label: "周视图" }].map((item) => <button aria-selected={view === item.id} className={`rounded-lg px-3 py-1.5 text-sm ${view === item.id ? "bg-white font-medium text-teal-900 shadow-sm" : "text-slate-500"}`} key={item.id} onClick={() => setView(item.id as "month" | "week")} role="tab" type="button">{item.label}</button>)}</div></section>
    {loading ? <Spinner label="正在读取日程"/> : <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white"><div className="grid grid-cols-7 border-b border-slate-200 bg-slate-50/80">{weekdays.map((day) => <div className="px-2 py-3 text-center text-xs font-medium text-slate-500 sm:px-3" key={day}>{day}</div>)}</div><div className={`grid grid-cols-7 ${view === "month" ? "auto-rows-[minmax(112px,1fr)]" : "auto-rows-[minmax(420px,1fr)]"}`}>{visibleDays.map((date) => { const today = dateKey(date) === dateKey(new Date()); const inMonth = date.getMonth() === cursor.getMonth(); return <div className={`min-w-0 border-b border-r border-slate-100 p-1.5 sm:p-2 ${view === "month" && !inMonth ? "bg-slate-50/60" : ""}`} key={date.toISOString()}><div className="mb-1.5 flex items-center justify-between"><span className={`flex h-7 min-w-7 items-center justify-center rounded-full px-1 text-xs font-medium ${today ? "bg-teal-800 text-white" : inMonth || view === "week" ? "text-slate-700" : "text-slate-300"}`}>{date.getDate()}</span>{today && <span className="hidden text-[10px] text-teal-700 sm:block">今天</span>}</div><div className="space-y-1">{eventsFor(date).map((event) => <button className={`block w-full truncate rounded-md border px-1.5 py-1 text-left text-[10px] leading-4 sm:px-2 sm:text-xs ${EVENT_TONE[event.event_type]}`} key={event.id} onClick={() => openEdit(event)} type="button"><span className="font-medium">{new Intl.DateTimeFormat("zh-CN", { hour: "2-digit", minute: "2-digit" }).format(new Date(event.start_at))}</span> {event.title}</button>)}</div></div>; })}</div>{events.length === 0 && <div className="p-4 text-center text-xs text-slate-400">这个时间范围还没有安排</div>}</section>}
    <div className="flex flex-wrap gap-x-4 gap-y-2 text-xs text-slate-500">{Object.entries(EVENT_LABEL).filter(([type]) => type !== "other").map(([type, label]) => <span className="inline-flex items-center gap-1.5" key={type}><i className={`h-2.5 w-2.5 rounded-sm ${type === "interview" ? "bg-teal-500" : type === "written_test" ? "bg-amber-500" : "bg-emerald-500"}`}/>{label}</span>)}</div>

    <Modal open={Boolean(draft)} title={selected ? "日程详情与编辑" : "新增日程"} subtitle={selected ? `${selected.company ?? "未关联公司"} · ${selected.job_title ?? "自定义日程"}` : "安排时间、地点与关联岗位。"} onClose={() => { setDraft(null); setSelected(null); }} maxWidthClass="max-w-xl" footer={<>{selected && <Button className="mr-auto" disabled={busy} onClick={() => void remove(selected)} variant="danger"><Trash2 size={14}/>删除日程</Button>}<Button onClick={() => { setDraft(null); setSelected(null); }} variant="secondary">取消</Button><Button disabled={busy || !draft?.title.trim() || !draft.start_at || !draft.end_at} onClick={() => draft && void save(draft)} variant="brand">{busy ? "保存中…" : "保存日程"}</Button></>}>
      {draft && <div className="grid gap-4 sm:grid-cols-2"><label className="space-y-1.5 text-xs font-medium text-slate-600 sm:col-span-2">日程标题<input className="w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-teal-600" onChange={(e) => setDraft({ ...draft, title: e.target.value })} value={draft.title} placeholder="例如：技术一面"/></label><label className="space-y-1.5 text-xs font-medium text-slate-600">日程类型<AppSelect ariaLabel="日程类型" onChange={(value) => setDraft({ ...draft, event_type: value as Draft["event_type"] })} options={TYPES} value={draft.event_type}/></label><label className="space-y-1.5 text-xs font-medium text-slate-600">关联投递<AppSelect ariaLabel="关联投递" onChange={(value) => setDraft({ ...draft, application_id: value })} options={appOptions} value={draft.application_id}/></label><label className="space-y-1.5 text-xs font-medium text-slate-600">开始时间<input className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm text-slate-900" onChange={(e) => setDraft({ ...draft, start_at: e.target.value })} type="datetime-local" value={draft.start_at}/></label><label className="space-y-1.5 text-xs font-medium text-slate-600">结束时间<input className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm text-slate-900" onChange={(e) => setDraft({ ...draft, end_at: e.target.value })} type="datetime-local" value={draft.end_at}/></label><label className="space-y-1.5 text-xs font-medium text-slate-600 sm:col-span-2">地点或会议链接<input className="w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm text-slate-900" onChange={(e) => setDraft({ ...draft, location_or_link: e.target.value })} placeholder="线上会议链接或办公地点" value={draft.location_or_link}/></label>{selected && <div className="rounded-xl bg-slate-50 p-3 text-xs text-slate-600 sm:col-span-2"><p className="flex items-center gap-1.5"><Clock3 size={14}/>{new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" }).format(new Date(selected.start_at))}</p>{selected.location_or_link && <p className="mt-1 flex items-center gap-1.5"><MapPin size={14}/>{selected.location_or_link}</p>}{selected.has_sprint_pack && selected.application_id && <Link className="mt-2 inline-flex font-medium text-teal-800 hover:underline" href={`/sprint/${selected.application_id}`}>打开冲刺准备包</Link>}</div>}</div>}
    </Modal>

    <Modal open={Boolean(conflict)} title="时间安排有重叠" subtitle="这个时间段已存在其他安排，请核对后再保存。" onClose={() => setConflict(null)} maxWidthClass="max-w-lg" footer={<><Button onClick={() => setConflict(null)} variant="secondary">返回调整</Button><Button disabled={busy} onClick={() => conflict && void save(conflict.payload, true)} variant="brand">仍然强制保存</Button></>}>
      <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950"><p className="font-semibold">{conflicting?.title || (typeof conflictEvent.title === "string" ? conflictEvent.title : "已有安排")}</p><p className="mt-1 text-xs text-amber-800">{conflicting?.start_at ? new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" }).format(new Date(conflicting.start_at)) : "冲突日程时间待确认"}{conflicting?.end_at ? ` – ${new Intl.DateTimeFormat("zh-CN", { timeStyle: "short" }).format(new Date(conflicting.end_at))}` : ""}</p><p className="mt-3 text-xs leading-5 text-amber-800">如果两件事可以同时进行，仍可强制保存；否则请返回调整时间。</p></div>
    </Modal>
  </main>;
}
