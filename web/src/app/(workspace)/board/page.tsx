"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { DndContext, PointerSensor, closestCorners, useDroppable, useSensor, useSensors, type DragEndEvent } from "@dnd-kit/core";
import { SortableContext, useSortable, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { CalendarClock, GripVertical, Plus, Timer } from "lucide-react";
import AppSelect from "@/components/ui/AppSelect";
import CircleBadge from "@/components/ui/CircleBadge";
import Modal from "@/components/ui/Modal";
import { Button, EmptyState, Spinner, StatusAlert } from "@/components/ui/Primitives";
import { apiRequest } from "@/lib/api";
import { formatShortDate, STAGE_OPTIONS } from "@/lib/format";
import type { ApplicationBoard, ApplicationCard, BoardColumn } from "@/lib/types";

const GROUPS = [
  { id: "wishlist", title: "待投递", stages: ["wishlist"], tone: "slate" as const },
  { id: "applied_screening", title: "已投递", stages: ["applied", "screening"], tone: "sky" as const },
  { id: "written_test", title: "笔试测评", stages: ["written_test"], tone: "indigo" as const },
  { id: "interview_1", title: "一面", stages: ["interview_1"], tone: "teal" as const },
  { id: "interview_2_3", title: "后续面试", stages: ["interview_2", "interview_3"], tone: "emerald" as const },
  { id: "hr", title: "HR 面", stages: ["hr"], tone: "amber" as const },
  { id: "offer_archived", title: "Offer / 归档", stages: ["offer", "rejected", "archived"], tone: "gold" as const },
];
const stageLabel = (stage: string) => STAGE_OPTIONS.find((option) => option.value === stage)?.label ?? stage;
const isUrgent = (date: string | null) => !!date && new Date(date).getTime() - Date.now() < 48 * 60 * 60 * 1000;

export default function BoardPage() {
  const [data, setData] = useState<ApplicationBoard | null>(null);
  const [busyId, setBusyId] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [scheduleSuggestion, setScheduleSuggestion] = useState<ApplicationCard | null>(null);
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }));

  const load = useCallback(async () => {
    setLoading(true);
    try { setData(await apiRequest<ApplicationBoard>("/applications/board")); setError(""); }
    catch (err) { setError(err instanceof Error ? err.message : "看板暂时无法加载"); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const columns = useMemo<BoardColumn[]>(() => GROUPS.map((group) => ({
    id: group.id, title: group.title, stages: group.stages,
    items: (data?.columns ?? []).flatMap((column) => column.items).filter((item) => group.stages.includes(item.stage)),
  })), [data]);

  async function move(item: ApplicationCard, stage: string, targetOrder = 0) {
    setBusyId(item.id); setError("");
    try {
      const result = await apiRequest<{ suggest_schedule?: boolean }>(`/applications/${item.id}/move`, { method: "PATCH", body: JSON.stringify({ target_stage: stage, target_order: targetOrder }) });
      await load();
      if (result?.suggest_schedule && ["written_test", "interview_1", "interview_2", "interview_3", "hr"].includes(stage)) setScheduleSuggestion(item);
    } catch (err) { setError(err instanceof Error ? err.message : "移动投递阶段失败"); }
    finally { setBusyId(""); }
  }

  async function onDragEnd(event: DragEndEvent) {
    const { active, over } = event;
    if (!over) return;
    const item = (data?.columns ?? []).flatMap((column) => column.items).find((card) => card.id === active.id);
    if (!item) return;
    const overId = String(over.id);
    const destination = columns.find((column) => column.id === overId || column.items.some((card) => card.id === overId));
    if (!destination) return;
    if (!destination.stages.includes(item.stage)) await move(item, destination.stages[0], destination.items.length);
  }

  const metrics = data?.metrics;
  const metricCards = [
    { label: "投递总数", value: metrics?.total ?? 0, note: "所有岗位" },
    { label: "进行中", value: metrics?.active ?? 0, note: "持续推进" },
    { label: "已进面", value: metrics?.interviewed ?? 0, note: `进面率 ${metrics?.interview_rate ?? 0}%` },
    { label: "Offer", value: metrics?.offers ?? 0, note: "阶段性成果" },
  ];

  return <main className="mx-auto max-w-[1680px] space-y-5 px-4 py-6 sm:px-6 lg:px-8">
    <header className="flex flex-wrap items-end justify-between gap-4"><div><p className="text-sm font-medium text-teal-700">求职进度</p><h1 className="mt-1 text-3xl font-semibold tracking-tight text-slate-950">投递漏斗</h1><p className="mt-2 text-sm text-slate-500">让每个机会都有明确的下一步。</p></div><Link href="/jobs"><Button variant="brand"><Plus size={16}/>添加岗位</Button></Link></header>
    {error && <StatusAlert>{error}</StatusAlert>}
    <section className="grid grid-cols-2 gap-3 xl:grid-cols-4">{metricCards.map((metric, index) => <div className="rounded-2xl border border-slate-200 bg-white px-4 py-4" key={metric.label}><div className="flex items-center justify-between"><p className="text-sm text-slate-500">{metric.label}</p><CircleBadge value={metric.value} tone={["slate", "sky", "teal", "gold"][index] as "slate" | "sky" | "teal" | "gold"}/></div><p className="mt-2 text-2xl font-semibold tabular-nums text-slate-950">{metric.value}</p><p className="mt-1 text-xs text-slate-400">{metric.note}</p></div>)}</section>
    {loading ? <Spinner label="正在整理投递进度"/> : <DndContext collisionDetection={closestCorners} onDragEnd={(event) => void onDragEnd(event)} sensors={sensors}><section className="-mx-4 overflow-x-auto px-4 pb-3 sm:-mx-6 sm:px-6 lg:-mx-8 lg:px-8 xl:mx-0 xl:overflow-visible xl:px-0"><div className="grid min-w-[1120px] grid-cols-4 gap-2.5 xl:min-w-0 xl:grid-cols-7">{columns.map((column) => <BoardLane key={column.id} column={column} onMove={move} busyId={busyId}/>)}</div></section></DndContext>}
    <Modal open={Boolean(scheduleSuggestion)} title="为下一轮做好安排" subtitle="阶段已更新，接下来可以把面试或测评加入日程。" onClose={() => setScheduleSuggestion(null)} footer={<><Button onClick={() => setScheduleSuggestion(null)} variant="secondary">稍后安排</Button><Link href={`/schedule?application_id=${scheduleSuggestion?.id ?? ""}`}><Button variant="brand"><CalendarClock size={15}/>前往面试日程</Button></Link></>}><div className="rounded-xl border border-teal-100 bg-teal-50/70 p-4"><p className="font-medium text-slate-900">{scheduleSuggestion?.company} · {scheduleSuggestion?.title}</p><p className="mt-1 text-sm text-slate-600">记录时间后，提醒和冲刺准备会更容易衔接。</p></div></Modal>
  </main>;
}

function BoardLane({ column, onMove, busyId }: { column: BoardColumn; onMove: (card: ApplicationCard, stage: string, order?: number) => void; busyId: string }) {
  const group = GROUPS.find((item) => item.id === column.id)!;
  const { setNodeRef, isOver } = useDroppable({ id: column.id });
  return <section className={`min-h-[360px] rounded-2xl border p-2.5 transition-colors ${isOver ? "border-teal-300 bg-teal-50/50" : "border-slate-200/80 bg-slate-50/70"}`} ref={setNodeRef}>
    <header className="mb-2.5 flex items-center justify-between gap-1.5 px-0.5"><h2 className="truncate text-xs font-semibold text-slate-700">{column.title}</h2><CircleBadge value={column.items.length} tone={group.tone}/></header>
    <SortableContext items={column.items.map((item) => item.id)} strategy={verticalListSortingStrategy}><div className="space-y-2">{column.items.map((item) => <SortableApplicationCard key={item.id} item={item} busy={busyId === item.id} onMove={onMove}/>)}</div></SortableContext>
    {column.items.length === 0 && <p className="px-1 py-6 text-center text-[11px] text-slate-400">拖入岗位以更新阶段</p>}
  </section>;
}

function SortableApplicationCard({ item, busy, onMove }: { item: ApplicationCard; busy: boolean; onMove: (card: ApplicationCard, stage: string, order?: number) => void }) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: item.id });
  const style = { transform: CSS.Transform.toString(transform), transition };
  return <article className={`rounded-xl border border-slate-200 bg-white p-3 shadow-sm shadow-slate-900/[0.025] ${isDragging ? "z-10 opacity-50" : ""}`} ref={setNodeRef} style={style}>
    <div className="flex items-start justify-between gap-1"><span className="rounded-full bg-teal-50 px-2 py-0.5 text-[10px] font-medium text-teal-800">{item.employment_type === "campus" ? "校招" : "全职"}</span><button aria-label="拖动岗位卡片" className="-mr-1 -mt-1 rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700" {...attributes} {...listeners} type="button"><GripVertical size={15}/></button></div>
    <p className="mt-2.5 truncate text-sm font-semibold text-slate-900" title={item.company}>{item.company}</p><p className="mt-0.5 line-clamp-2 min-h-8 text-xs leading-4 text-slate-600">{item.title}</p>
    <div className="mt-2 border-t border-slate-100 pt-2 text-[10px] leading-4 text-slate-500"><p className="truncate">简历：{item.resume_title ? `${item.resume_title}${item.resume_version ? ` · v${item.resume_version}` : ""}` : "尚未绑定"}</p>{item.deadline_at && <p className={`mt-1 flex items-center gap-1 ${isUrgent(item.deadline_at) ? "font-medium text-amber-700" : ""}`}><Timer size={11}/>截止 {formatShortDate(item.deadline_at)}</p>}{item.next_interview_at && <p className="mt-1 flex items-center gap-1"><CalendarClock size={11}/>面试 {formatShortDate(item.next_interview_at)}</p>}</div>
    <div className="mt-2.5"><AppSelect ariaLabel="移动投递阶段" className="w-full" disabled={busy} onChange={(stage) => onMove(item, stage)} options={STAGE_OPTIONS} size="sm" value={item.stage}/></div>
  </article>;
}
