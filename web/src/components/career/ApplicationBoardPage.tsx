"use client";

import { closestCorners, DndContext, KeyboardSensor, PointerSensor, type DragEndEvent, useDroppable, useSensor, useSensors } from "@dnd-kit/core";
import { SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { ArrowRight, BriefcaseBusiness, CalendarPlus, Clock3, FileText, GripVertical, LoaderCircle } from "lucide-react";
import { useRouter } from "next/navigation";
import React, { useCallback, useEffect, useState } from "react";

import { ApiError, apiRequest } from "@/lib/api";
import { loadAuthSession } from "@/lib/auth";
import AppSelect from "@/components/shared/AppSelect";
import type { ApplicationBoard, ApplicationCard, BoardColumn } from "@/lib/career";
import { resolveBoardDrop } from "@/lib/career";

const STAGES = [
  ["wishlist", "待投递"], ["applied", "已投递"], ["screening", "筛选中"],
  ["written_test", "笔试 / 测评"], ["interview_1", "一面"], ["interview_2", "二面"],
  ["interview_3", "三面"], ["hr", "HR 面"], ["offer", "Offer"], ["archived", "已归档"], ["rejected", "已淘汰"],
];

export default function ApplicationBoardPage() {
  const router = useRouter();
  const [token, setToken] = useState<string | null>(null);
  const [board, setBoard] = useState<ApplicationBoard | null>(null);
  const [loading, setLoading] = useState(true);
  const [moving, setMoving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [schedulePrompt, setSchedulePrompt] = useState<ApplicationCard | null>(null);
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  const loadBoard = useCallback(async (accessToken: string) => {
    setLoading(true);
    try {
      setBoard(await apiRequest<ApplicationBoard>("/applications/board", { accessToken }));
      setError(null);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "投递看板读取失败，请稍后重试");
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
    void loadBoard(session.access_token);
  }, [loadBoard, router]);

  const moveApplication = useCallback(async (application: ApplicationCard, targetStage: string, targetOrder: number) => {
    if (!token || moving || application.stage === targetStage && application.position_order === targetOrder) return;
    setMoving(true);
    setError(null);
    try {
      const result = await apiRequest<ApplicationCard & { suggest_schedule?: boolean }>(
        `/applications/${application.id}/move`,
        {
          method: "PATCH",
          accessToken: token,
          body: JSON.stringify({ target_stage: targetStage, target_order: targetOrder }),
        },
      );
      if (result.suggest_schedule) setSchedulePrompt({ ...application, stage: targetStage });
      await loadBoard(token);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "看板移动失败，请重试");
    } finally {
      setMoving(false);
    }
  }, [loadBoard, moving, token]);

  function handleDragEnd(event: DragEndEvent) {
    if (!board || !event.over) return;
    const application = board.columns.flatMap((column) => column.items).find((item) => item.id === String(event.active.id));
    const target = resolveBoardDrop(board, String(event.active.id), String(event.over.id));
    if (application && target) void moveApplication(application, target.target_stage, target.target_order);
  }

  const metrics = board?.metrics;
  return (
    <div className="career-page board-page">
      <div className="workspace-compact-bar">
        <div className="workspace-compact-heading">
          <h1>投递漏斗</h1>
          <span>支持跨列拖拽或下拉调整阶段</span>
        </div>
        <div className="workspace-compact-actions">
          <button className="button button-secondary" onClick={() => router.push("/jobs")} type="button"><BriefcaseBusiness size={15} />添加岗位</button>
        </div>
      </div>

      {metrics && <section aria-label="投递漏斗指标" className="board-metrics">
        <Metric label="投递总数" value={metrics.total} detail="收藏机会持续沉淀" />
        <Metric label="进行中" value={metrics.active} detail="还在推进的机会" />
        <Metric label="已进面" value={metrics.interviewed} detail={`${metrics.interview_rate.toFixed(1)}% 进面率`} />
        <Metric label="Offer" value={metrics.offers} detail="新的职业选择" />
      </section>}

      {error && <p className="career-error" role="alert">{error}</p>}
      {loading && !board ? <div className="career-loading" role="status"><LoaderCircle className="career-spinner" size={16} />正在载入投递看板…</div> : board && (
        <DndContext collisionDetection={closestCorners} onDragEnd={handleDragEnd} sensors={sensors}>
          <div aria-label="投递阶段看板" className="application-board-scroll">
            {board.columns.map((column) => <BoardStageColumn key={column.id} column={column} busy={moving} onMove={moveApplication} />)}
          </div>
        </DndContext>
      )}

      {schedulePrompt && <div className="career-modal-backdrop" onClick={() => setSchedulePrompt(null)}>
        <section aria-label="快捷创建面试日程" aria-modal="true" className="schedule-suggestion-modal" onClick={(event) => event.stopPropagation()} role="dialog">
          <span className="schedule-suggestion-icon"><CalendarPlus size={19} /></span>
          <h2>面试阶段已更新</h2>
          <p>{schedulePrompt.company} · {schedulePrompt.title}，要顺手安排面试时间吗？</p>
          <button className="button button-primary" onClick={() => router.push(`/schedule?application_id=${encodeURIComponent(schedulePrompt.id)}`)} type="button">前往面试日程<ArrowRight size={15} /></button>
          <button className="schedule-suggestion-dismiss" onClick={() => setSchedulePrompt(null)} type="button">稍后安排</button>
        </section>
      </div>}
    </div>
  );
}

function Metric({ label, value, detail }: { label: string; value: number; detail: string }) {
  return <article className="board-metric"><span>{label}</span><strong>{value.toLocaleString("zh-CN")}</strong><small>{detail}</small></article>;
}

function BoardStageColumn({ column, busy, onMove }: { column: BoardColumn; busy: boolean; onMove: (application: ApplicationCard, stage: string, order: number) => Promise<void> }) {
  const { setNodeRef, isOver } = useDroppable({ id: column.id });
  return (
    <section aria-label={column.title} className={`board-stage-column stage-${column.id}${isOver ? " is-over" : ""}`} ref={setNodeRef}>
      <header className={`board-stage-heading stage-${column.id}`}><div><h2>{column.title}</h2><span className="board-stage-count">{column.items.length}</span></div></header>
      <SortableContext items={column.items.map((item) => item.id)} strategy={verticalListSortingStrategy}>
        <div className="board-stage-items">
          {column.items.map((application) => <SortableApplicationCard key={application.id} application={application} busy={busy} onMove={onMove} />)}
          {!column.items.length && <p className="board-column-empty">拖到这里，记录下一步</p>}
        </div>
      </SortableContext>
    </section>
  );
}

function SortableApplicationCard({ application, busy, onMove }: { application: ApplicationCard; busy: boolean; onMove: (application: ApplicationCard, stage: string, order: number) => Promise<void> }) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: application.id });
  const deadlineHours = application.deadline_at ? Math.ceil((Date.parse(application.deadline_at) - Date.now()) / 3_600_000) : null;
  const deadlineUrgent = deadlineHours !== null && deadlineHours >= 0 && deadlineHours < 48;
  const nextInterview = application.next_interview_at
    ? new Intl.DateTimeFormat("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" }).format(new Date(application.next_interview_at))
    : null;
  const style = {
    transform: CSS.Transform.toString(transform),
    transition,
    opacity: isDragging ? 0.55 : 1,
  };
  return (
    <article className="application-card" ref={setNodeRef} style={style}>
      <div className="application-card-topline"><span className="application-type-badge">{application.employment_type === "campus" ? "校招" : "全职"}</span><button aria-label={`拖动 ${application.company} ${application.title}`} className="application-drag-handle" type="button" {...attributes} {...listeners}><GripVertical size={15} /></button></div>
      <h3>{application.company}</h3><h4>{application.title}</h4>
      <div className="application-card-meta">{application.resume_title ? <span><FileText size={12} />{application.resume_title} · v{application.resume_version}</span> : <span><FileText size={12} />未绑定简历</span>}</div>
      {application.deadline_at && <p className={deadlineUrgent ? "application-deadline is-urgent" : "application-deadline"}><Clock3 size={12} />截止 {new Intl.DateTimeFormat("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" }).format(new Date(application.deadline_at))}{deadlineUrgent && <b>剩余 {deadlineHours}h</b>}</p>}
      {nextInterview && <p className="application-interview-time"><CalendarPlus size={12} />下次面试 · {nextInterview}</p>}
      <label className="application-stage-control">移动到<AppSelect ariaLabel={`${application.company} ${application.title} 投递阶段`} disabled={busy} onChange={(stage) => void onMove(application, stage, 9999)} value={application.stage} size="sm" options={STAGES.map(([stage, label]) => ({ value: stage, label }))} /></label>
    </article>
  );
}
