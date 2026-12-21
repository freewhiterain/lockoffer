"use client";

import { useEffect, useState, type ReactNode, type FormEvent } from "react";
import {
  DndContext,
  DragOverlay,
  PointerSensor,
  KeyboardSensor,
  closestCenter,
  pointerWithin,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core";
import { sortableKeyboardCoordinates } from "@dnd-kit/sortable";
import {
  ApplicationResume,
  ApplicationResumePreview,
  resumeLabel,
} from "@/components/career/ApplicationResume";
import { employment } from "@/components/career/JobEditor";
import Link from "next/link";
import {
  ArrowDown,
  ArrowUp,
  CalendarDays,
  ChevronDown,
  FileText,
  GripVertical,
  Plus,
  Search,
  Trash2,
} from "lucide-react";
import { Dialog, Notice, Loading } from "@/components/kit";
import { ApiError } from "@/lib/api";
import { STAGE_OPTIONS, formatShortDate } from "@/lib/format";
import { interviewWait, scheduleHref } from "@/lib/schedule";
import type { ApplicationBoard, ApplicationCard as Card } from "@/lib/types";
import {
  allCards,
  ConfirmRemoval,
  localInput,
  save,
  stageName,
  Status,
  useAction,
  useResource,
} from "@/components/career/workflow";
import css from "@/components/career/career.module.css";

function CardEditor({
  card,
  close,
  updated,
  remove,
  preview,
}: {
  card: Card;
  close: () => void;
  updated: () => void;
  remove: () => void;
  preview: () => void;
}) {
  const resumes =
    useResource<{ id: string; title: string; version: number }[]>("/resumes");
  const action = useAction();
  const [selection, setSelection] = useState("keep");
  const selected = resumes.data?.find((item) => item.id === selection);
  const current = resumes.data?.find((item) => item.id === card.resume_id);
  const canSave =
    !action.busy &&
    (selection === "keep" || selection === "" || (!!selected && !resumes.pending));

  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!canSave) return;
    const fields = new FormData(e.currentTarget);
    const deadline = String(fields.get("deadline") || "");
    const binding = selected
      ? { resume_id: selected.id, expected_resume_version: selected.version }
      : selection === ""
        ? { resume_id: null }
        : {};
    void action.run(async () => {
      try {
        await save("/applications/" + card.id, "PATCH", {
          ...binding,
          deadline_at: deadline ? new Date(deadline).toISOString() : null,
          notes: fields.get("notes") || null,
        });
      } catch (error) {
        if (selected && error instanceof ApiError && error.status === 409) {
          setSelection("reselect");
          resumes.reload();
          throw new Error("简历已更新，请重新选择投递简历。跟进记录和截止时间已保留。");
        }
        throw error;
      }
      updated();
    });
  }
  return (
    <Dialog
      title={card.company + " · " + card.title}
      onClose={() => !action.busy && close()}
    >
      <form className="stack" onSubmit={submit}>
        <div className="row">
          <Link
            className="button secondary"
            href={"/interviews?application_id=" + card.id}
          >
            模拟面试
          </Link>
          <Link
            className="button secondary"
            href={"/schedule?application_id=" + card.id}
          >
            安排日程
          </Link>
          <Link className="button secondary" href={"/sprint/" + card.id}>
            冲刺包
          </Link>
          <Link
            className="button secondary"
            href={"/resumes?job_id=" + card.job_id}
          >
            定制简历
          </Link>
        </div>
        <ApplicationResume
          card={card}
          draftVersion={resumes.data ? current?.version ?? null : card.latest_resume_version}
          preview={preview}
        />
        {resumes.pending && <Loading />}
        {resumes.error && (
          <Notice retry={resumes.reload}>{resumes.error}</Notice>
        )}
        {resumes.data && (
          <label className="field">
            投递简历
            <select
              data-initial-focus
              name="resume"
              disabled={action.busy || resumes.pending}
              value={selection}
              onChange={(event) => {
                setSelection(event.target.value);
                action.clear();
              }}
            >
              {selection === "reselect" && (
                <option value="reselect" disabled>
                  请重新选择投递简历
                </option>
              )}
              <option value="keep">
                {card.resume_id ? "保留" + resumeLabel(card) : "暂不关联"}
              </option>
              {resumes.data.map((r) => {
                const same = r.id === card.resume_id;
                if (same && card.resume_revision_id && r.version === card.resume_version)
                  return null;
                return (
                  <option key={r.id} value={r.id}>
                    {card.resume_id && (same && !card.resume_revision_id ? "确认使用" : "改用")}
                    {r.title} · v{r.version}
                  </option>
                );
              })}
              {card.resume_id && <option value="">解除关联</option>}
            </select>
          </label>
        )}
        <label className="field">
          截止时间
          <input
            name="deadline"
            type="datetime-local"
            defaultValue={card.deadline_at ? localInput(card.deadline_at) : ""}
          />
        </label>
        <label className="field">
          跟进记录
          <textarea
            name="notes"
            rows={4}
            maxLength={2000}
            placeholder="联系人、反馈或下一步安排"
            defaultValue={card.notes ?? ""}
          />
        </label>
        {action.error && <Notice>{action.error}</Notice>}
        <div className="row between">
          <button
            type="button"
            disabled={action.busy}
            onClick={remove}
            className="button ghost"
          >
            <Trash2 size={16} />
            移除投递
          </button>
          <button disabled={!canSave} className="button">
            保存记录
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function Lane({
  id,
  title,
  count,
  children,
}: {
  id: string;
  title: string;
  count: number;
  children: ReactNode;
}) {
  const { setNodeRef, isOver } = useDroppable({ id });
  return (
    <section
      ref={setNodeRef}
      className={css.lane}
      data-target={isOver}
      data-lane={id}
    >
      <h2>
        {title} <small>{count}</small>
      </h2>
      {count === 0 && (
        <p className={css.dropHint}>
          {isOver ? "松开放到这里" : "拖放投递卡片到这里"}
        </p>
      )}
      {children}
    </section>
  );
}

function Ticket({
  card,
  group,
  disabled,
  move,
  edit,
  now,
}: {
  card: Card;
  group: Card[];
  disabled: boolean;
  move: (card: Card, stage: string, order?: number) => void;
  edit: () => void;
  now: number;
}) {
  const drag = useDraggable({ id: card.id, disabled });
  const drop = useDroppable({ id: card.id });
  const index = group.indexOf(card);
  const minutes = card.next_interview_at
    ? Math.ceil((Date.parse(card.next_interview_at) - now) / 60_000)
    : 0;
  const deadline = card.deadline_at
    ? Math.ceil((Date.parse(card.deadline_at) - now) / 3600000)
    : 0;
  return (
    <article
      ref={drop.setNodeRef}
      className={css.ticket}
      data-target={drop.isOver}
      data-dragging={drag.isDragging}
    >
      <div ref={drag.setNodeRef} className={css.cardBody}>
        <div className={css.cardHead}>
          <button
            className={css.ticketTitle}
            onClick={() => edit()}
            disabled={disabled}
          >
            <span>
              <strong>{card.company}</strong>
              <small>{card.title}</small>
            </span>
          </button>
          <button
            ref={drag.setActivatorNodeRef}
            {...drag.listeners}
            {...drag.attributes}
            aria-label={"拖动" + card.company}
            className={css.grip}
          >
            <GripVertical size={17} />
          </button>
        </div>
        <div className={css.meta}>
          <div className="row">
            {card.employment_type !== "unspecified" && (
              <span className="badge">
                {employment[card.employment_type] ?? card.employment_type}
              </span>
            )}
            {minutes > 0 && minutes <= 48 * 60 && (
              <Link className={css.urgent} href={"/sprint/" + card.id}>
                距面试 {interviewWait(minutes)} · 冲刺包
              </Link>
            )}
          </div>
          {card.resume_id && (
            <span>
              <FileText size={14} />
              {resumeLabel(card, true)}
            </span>
          )}
          <Link
            href={
              card.next_interview_at
                ? scheduleHref(card.next_interview_id)
                : "/schedule?application_id=" + card.id
            }
          >
            <CalendarDays size={14} />
            {card.next_interview_at
              ? "面试 " + formatShortDate(card.next_interview_at)
              : "安排日程"}
          </Link>
          {card.deadline_at && (
            <span
              className={
                deadline > 0 && deadline <= 48 ? css.urgent : undefined
              }
            >
              截止 {formatShortDate(card.deadline_at)}
            </span>
          )}
          {card.notes && <small>{card.notes}</small>}
        </div>
        <div className={css.mover}>
          <label>
            <select
              aria-label={card.company + " 投递阶段"}
              value={card.stage}
              disabled={disabled}
              onChange={(e) => move(card, e.target.value)}
            >
              {STAGE_OPTIONS.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </select>
            <ChevronDown size={13} />
          </label>
          <button
            disabled={disabled || index <= 0}
            aria-label={"上移" + card.company}
            onClick={() => move(card, card.stage, index - 1)}
          >
            <ArrowUp size={15} />
          </button>
          <button
            disabled={disabled || index >= group.length - 1}
            aria-label={"下移" + card.company}
            onClick={() => move(card, card.stage, index + 1)}
          >
            <ArrowDown size={15} />
          </button>
        </div>
      </div>
    </article>
  );
}

export default function BoardPage() {
  const board = useResource<ApplicationBoard>("/applications/board");
  const [editing, setEditing] = useState<Card>();
  const [preview, setPreview] = useState<Card>();
  const [removing, setRemoving] = useState<Card>();
  const [schedule, setSchedule] = useState<Card>();
  const [status, setStatus] = useState("");
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<"board" | "list">(() =>
    typeof window !== "undefined" &&
    window.matchMedia?.("(max-width: 760px)").matches
      ? "list"
      : "board",
  );
  const [dragged, setDragged] = useState<string>();
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 60000);
    return () => clearInterval(timer);
  }, []);
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor, {
      coordinateGetter: sortableKeyboardCoordinates,
    }),
  );
  const action = useAction();
  const cards = allCards(board.data);
  const metrics = board.data?.metrics;
  const moving = cards.find((card) => card.id === dragged);
  const visible = (item: Card) =>
    [item.title, item.company, item.notes]
      .join(" ")
      .toLowerCase()
      .includes(query.trim().toLowerCase());

  function changed(text: string) {
    setStatus(text);
    setEditing(undefined);
    setRemoving(undefined);
    board.reload();
  }
  function move(item: Card, stage: string, order = 0) {
    if (
      item.stage === stage &&
      order === cards.filter((card) => card.stage === stage).indexOf(item)
    )
      return;
    setStatus("");
    void action.run(async () => {
      const result = await save<Card & { suggest_schedule: boolean }>(
        "/applications/" + item.id + "/move",
        "PATCH",
        {
          target_stage: stage,
          target_order: order,
        },
      );
      changed(item.company + " · 已更新至" + stageName(stage));
      if (result.suggest_schedule && item.stage !== stage) setSchedule(item);
    });
  }
  function drop({ active, over }: DragEndEvent) {
    setDragged(undefined);
    const item = cards.find((card) => card.id === active.id);
    if (!over || !item || over.id === active.id) return;
    const target = cards.find((card) => card.id === over.id);
    const column = board.data?.columns.find((column) => column.id === over.id);
    const stage =
      target?.stage ??
      (column?.stages.includes(item.stage) ? item.stage : column?.stages[0]);
    if (!stage) return;
    const peers = cards.filter(
      (card) => card.stage === stage && card.id !== item.id,
    );
    const rect = active.rect.current.translated;
    const after =
      rect && rect.top + rect.height / 2 > over.rect.top + over.rect.height / 2;
    const order = target
      ? peers.indexOf(target) + (after ? 1 : 0)
      : peers.length;
    move(item, stage, order);
  }
  return (
    <div className="page">
      <header className="heading">
        <h1>投递看板</h1>
        <Link className="button" href="/jobs">
          <Plus size={17} />
          从岗位添加
        </Link>
      </header>
      {board.pending && !board.data && <Loading />}
      {board.error && <Notice retry={board.reload}>{board.error}</Notice>}
      {action.error && <Notice>{action.error}</Notice>}
      <Status text={status} />
      {metrics &&
        (metrics.total === 0 ? (
          <div className={"panel empty " + css.empty}>
            <h2>把第一个机会加到看板</h2>
            <p>收藏岗位后，选择“加入看板”即可记录投递进度。</p>
            <Link href="/jobs" className="button">
              去收藏岗位
            </Link>
          </div>
        ) : (
          <>
            <div className={css.summary}>
              <strong>{metrics.active} 个进行中</strong>
              <span>共记录 {metrics.total}</span>
              <span>
                当前面试或 Offer {metrics.interviewed} 个，占全部记录 {metrics.interview_rate}%
              </span>
              <span>其中 Offer {metrics.offers} 个</span>
            </div>
            <div className="row between">
              <label className={css.search}>
                <Search size={17} />
                <input
                  type="search"
                  aria-label="搜索投递"
                  placeholder="搜索公司、职位或备注"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
              </label>
              <div
                className={"tabs " + css.modes}
                role="group"
                aria-label="显示方式"
              >
                <button
                  aria-pressed={mode === "board"}
                  onClick={() => setMode("board")}
                >
                  看板
                </button>
                <button
                  aria-pressed={mode === "list"}
                  onClick={() => setMode("list")}
                >
                  列表
                </button>
              </div>
            </div>
            {!cards.some(visible) && (
              <p className="empty">没有符合条件的记录</p>
            )}
            <DndContext
              sensors={sensors}
              collisionDetection={(args) => {
                if (!args.pointerCoordinates) return closestCenter(args);
                const hits = pointerWithin(args);
                const card = hits.find((hit) =>
                  cards.some((card) => card.id === hit.id),
                );
                return card ? [card] : hits;
              }}
              onDragStart={({ active }) => setDragged(String(active.id))}
              onDragCancel={() => setDragged(undefined)}
              onDragEnd={drop}
            >
              <div
                className={mode === "board" ? css.board : css.list}
                role="region"
                aria-label="投递阶段"
                tabIndex={0}
                aria-busy={board.pending}
              >
                {board.data?.columns.map((column) => {
                  const filtered = column.items.filter(visible);
                  if (mode === "list" && !filtered.length) return null;
                  return (
                    <Lane
                      key={column.id}
                      id={column.id}
                      title={column.title}
                      count={filtered.length}
                    >
                      {filtered.map((card) => (
                        <Ticket
                          key={card.id}
                          card={card}
                          group={column.items.filter(
                            (item) => item.stage === card.stage,
                          )}
                          move={move}
                          edit={() => setEditing(card)}
                          disabled={action.busy || board.pending}
                          now={now}
                        />
                      ))}
                    </Lane>
                  );
                })}
              </div>
              <DragOverlay>
                {moving && (
                  <div className={css.ticket}>
                    <strong>{moving.company}</strong>
                    <small>{moving.title}</small>
                  </div>
                )}
              </DragOverlay>
            </DndContext>
          </>
        ))}
      {editing && (
        <CardEditor
          card={editing}
          close={() => setEditing(undefined)}
          updated={() => changed("已保存投递记录")}
          remove={() => setRemoving(editing)}
          preview={() => setPreview(editing)}
        />
      )}
      {preview && (
        <ApplicationResumePreview card={preview} close={() => setPreview(undefined)} />
      )}
      {removing && (
        <ConfirmRemoval
          title={"移除 " + removing.company + " 的投递？"}
          detail="关联日程与冲刺包也会移除，保留岗位、面试报告与聊天记录。"
          close={() => setRemoving(undefined)}
          remove={async () => {
            await save("/applications/" + removing.id, "DELETE");
            changed("已移除投递");
          }}
        />
      )}
      {schedule && (
        <Dialog title="安排下一场面试" onClose={() => setSchedule(undefined)}>
          <div className="stack">
            <p>
              {schedule.company} · {schedule.title}{" "}
              的阶段已更新，要把时间记到日程里吗？
            </p>
            <div className={css.actions}>
              <button
                className="button secondary"
                onClick={() => setSchedule(undefined)}
              >
                稍后
              </button>
              <Link
                className="button"
                href={"/schedule?application_id=" + schedule.id}
              >
                安排日程
              </Link>
            </div>
          </div>
        </Dialog>
      )}
    </div>
  );
}
