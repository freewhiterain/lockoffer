"use client";

import React, { useEffect, useId, useRef, useState } from "react";
import {
  DndContext,
  KeyboardSensor,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
} from "@dnd-kit/core";
import {
  SortableContext,
  arrayMove,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { ArrowDown, ArrowUp, ChevronDown, GripVertical, Plus, Trash2 } from "lucide-react";
import { JobPicker } from "./ResumeTools";
import {
  RESUME_TEMPLATES,
  sections,
  type DocumentContent,
  type Draft,
  type Entries,
  type Section,
} from "./templates";
import css from "./editor.module.css";

type Edit = (changes: Partial<Draft>) => void;
type Mutate = (operation: (content: DocumentContent) => void) => void;
type Entry = Entries[Section];
type FieldTarget = { path: string };

function useFieldFocus(target?: FieldTarget, open = true) {
  const container = useRef<HTMLDivElement>(null);
  const last = useRef<FieldTarget | undefined>(undefined);
  useEffect(() => {
    if (!target || !open || !container.current || last.current === target) return;
    const line = target.path.match(/^(.+\.(?:tech_stack|highlights))\.(\d+)$/);
    const name = line?.[1] ?? target.path;
    const fields = container.current.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>(
      "input[name], textarea[name]",
    );
    const field = Array.from(fields).find((item) => item.name === name);
    if (!field) return;
    last.current = target;
    const details = field.closest("details");
    if (details) details.open = true;
    field.focus({ preventScroll: true });
    if (line) {
      const lines = field.value.split("\n");
      const index = Number(line[2]);
      if (index < lines.length) {
        const start = lines.slice(0, index).reduce((offset, text) => offset + text.length + 1, 0);
        field.setSelectionRange(start, start + lines[index].length);
      }
    }
    field.scrollIntoView?.({ block: "center" });
  }, [target, open]);
  return container;
}

function entry(section: Section): Entry {
  const id = crypto.randomUUID();
  const dates = { id, start_date: "", end_date: "" };
  switch (section) {
    case "education":
      return { ...dates, school: "", degree: "", gpa: "", highlights: [] };
    case "internships":
      return { ...dates, company: "", role: "", city: "", bullets: [] };
    case "projects":
      return { ...dates, name: "", role: "", tech_stack: [], bullets: [] };
    case "skills":
      return { id, category: "", items: "" };
    case "awards":
      return { id, title: "", date: "", detail: "" };
  }
}

const labels = {
  school: "学校与专业",
  degree: "学历",
  gpa: "绩点",
  company: "公司",
  role: "角色或职位",
  city: "城市",
  name: "项目名称",
  category: "技能分组",
  items: "技能清单",
  title: "奖项",
  date: "获奖日期",
  detail: "详情",
  start_date: "开始时间",
  end_date: "结束时间",
};
const fields: Record<Section, (keyof typeof labels)[]> = {
  education: ["school", "degree", "start_date", "end_date", "gpa"],
  internships: ["company", "role", "start_date", "end_date", "city"],
  projects: ["name", "role", "start_date", "end_date"],
  skills: ["category", "items"],
  awards: ["title", "date", "detail"],
};
function limit(key: keyof typeof labels) {
  if (key === "items") return 1000;
  if (key === "detail") return 500;
  return key.endsWith("date") ? 32 : 240;
}

function Remove({ label, action }: { label: string; action: () => void }) {
  return (
    <button
      type="button"
      className="icon-button"
      aria-label={label}
      title={label}
      onClick={() => {
        if (window.confirm(`确定${label}？`)) action();
      }}
    >
      <Trash2 size={15} />
    </button>
  );
}

function EntryForm({
  section,
  index,
  value,
  mutate,
}: {
  section: Section;
  index: number;
  value: Entry;
  mutate: Mutate;
}) {
  const change = (operation: (item: Entry) => void) =>
    mutate((data) => operation(data[section][index]));
  const remove = () =>
    mutate((data) => {
      data[section].splice(index, 1);
    });
  const listKey =
    "highlights" in value ? "highlights" : "tech_stack" in value ? "tech_stack" : null;
  const list =
    "highlights" in value ? value.highlights : "tech_stack" in value ? value.tech_stack : [];
  const listLabel = listKey === "highlights" ? "教育亮点" : "技术栈";
  return (
    <div className={`stack ${css.entry}`}>
      <div className="between">
        <strong>
          {sections[section]} {index + 1}
        </strong>
        <div className="row">
          {index > 0 && (
            <button
              className="button ghost"
              type="button"
              onClick={() =>
                mutate((data) => {
                  const entries: Entry[] = data[section];
                  entries.unshift(...entries.splice(index, 1));
                })
              }
            >
              置于首位
            </button>
          )}
          <Remove label={`删除第 ${index + 1} 条${sections[section]}`} action={remove} />
        </div>
      </div>
      <div className={css.grid}>
        {fields[section].map((key) => (
          <label className="field" key={key}>
            {labels[key]}
            <input
              name={`${section}.${index}.${key}`}
              maxLength={limit(key)}
              value={Reflect.get(value, key) ?? ""}
              onChange={(e) => change((item) => Reflect.set(item, key, e.target.value))}
            />
          </label>
        ))}
      </div>
      {listKey && (
        <label className="field">
          {listLabel}（每行一项）
          <textarea
            name={`${section}.${index}.${listKey}`}
            rows={2}
            value={list.join("\n")}
            onChange={(e) => {
              const lines = e.target.value.split("\n");
              const maximum = listKey === "tech_stack" ? 30 : 12;
              if (lines.length > maximum || lines.some((line) => line.length > 240)) {
                window.alert(`最多 ${maximum} 项，每项不超过 240 字。`);
                return;
              }
              change((item) => Reflect.set(item, listKey, lines));
            }}
          />
        </label>
      )}
      {"bullets" in value && (
        <>
          {value.bullets.map((point, i) => (
            <div key={point.id} className={css.point}>
              <label className="field">
                成果 {i + 1}
                <textarea
                  name={`${section}.${index}.bullets.${i}.text`}
                  rows={3}
                  value={point.text}
                  maxLength={1600}
                  placeholder="你做了什么？怎样验证结果？"
                  onChange={(e) =>
                    change((item) => {
                      if ("bullets" in item) item.bullets[i].text = e.target.value;
                    })
                  }
                />
              </label>
              <Remove
                label={`删除成果 ${i + 1}`}
                action={() =>
                  change((item) => {
                    if ("bullets" in item) item.bullets.splice(i, 1);
                  })
                }
              />
            </div>
          ))}
          <button
            className="button secondary"
            type="button"
            disabled={value.bullets.length >= 20}
            onClick={() =>
              change((item) => {
                if ("bullets" in item) item.bullets.push({ id: crypto.randomUUID(), text: "" });
              })
            }
          >
            <Plus size={15} /> 添加成果
          </button>
        </>
      )}
    </div>
  );
}

function SortableSection({
  section,
  content,
  mutate,
  move,
  target,
}: {
  section: Section;
  content: DocumentContent;
  mutate: Mutate;
  move: (from: number, to: number) => void;
  target?: FieldTarget;
}) {
  const { setNodeRef, attributes, listeners, transform, transition } = useSortable({ id: section });
  const [open, setOpen] = useState(false);
  const fields = useFieldFocus(target, open);
  useEffect(() => {
    if (target) setOpen(true);
  }, [target]);
  const position = content.section_order.indexOf(section);
  const name = sections[section];
  const items = content[section];
  return (
    <div
      ref={setNodeRef}
      className={css.part}
      style={{ transform: CSS.Transform.toString(transform), transition }}
    >
      <div className={css.bar}>
        <button
          type="button"
          className="icon-button"
          aria-label={`拖动${name}`}
          style={{ touchAction: "none" }}
          {...attributes}
          {...listeners}
        >
          <GripVertical size={16} />
        </button>
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
          {name} <small>{items.length}</small>
          <ChevronDown size={15} />
        </button>
        <button
          type="button"
          className="icon-button"
          aria-label={`上移${name}`}
          disabled={position === 0}
          onClick={() => move(position, position - 1)}
        >
          <ArrowUp size={15} />
        </button>
        <button
          type="button"
          className="icon-button"
          aria-label={`下移${name}`}
          disabled={position === content.section_order.length - 1}
          onClick={() => move(position, position + 1)}
        >
          <ArrowDown size={15} />
        </button>
      </div>
      {open && (
        <div className="stack" ref={fields}>
          {items.map((value, i) => (
            <EntryForm key={value.id} value={value} index={i} section={section} mutate={mutate} />
          ))}
          <button
            type="button"
            className="button secondary"
            disabled={items.length >= 30}
            onClick={() =>
              mutate((data) => {
                const entries: Entry[] = data[section];
                entries.push(entry(section));
              })
            }
          >
            <Plus size={15} /> 添加{name}
          </button>
        </div>
      )}
    </div>
  );
}

export function EditorFields({
  draft,
  edit,
  target,
}: {
  draft: Draft;
  edit: Edit;
  target?: FieldTarget;
}) {
  const dndId = useId();
  const basicFields = useFieldFocus(target?.path.startsWith("basics.") ? target : undefined);
  const content = draft.content_json;
  const mutate: Mutate = (operation) => {
    const updated = structuredClone(content);
    operation(updated);
    edit({ content_json: updated });
  };
  const move = (from: number, to: number) =>
    mutate((data) => {
      data.section_order = arrayMove(data.section_order, from, to);
    });
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const basics = content.basics;
  return (
    <div className="stack" ref={basicFields}>
      <JobPicker
        value={draft.target_job_id ?? ""}
        onChange={(id) => edit({ target_job_id: id || null })}
      />
      <details open className={css.part}>
        <summary>基本信息</summary>
        <div className={css.grid}>
          {(
            [
              ["name", "姓名", 80],
              ["headline", "求职方向", 160],
              ["phone", "电话", 40],
              ["email", "邮箱", 254],
              ["city", "城市", 80],
            ] as const
          ).map(([key, label, max]) => (
            <label className="field" key={key}>
              {label}
              <input
                name={"basics." + key}
                maxLength={max}
                value={basics[key]}
                onChange={(e) =>
                  mutate((data) => {
                    data.basics[key] = e.target.value;
                  })
                }
              />
            </label>
          ))}
        </div>
        {basics.links.map((link, i) => (
          <div key={i} className={css.point}>
            <div className={css.grid}>
              <label className="field">
                链接名称
                <input
                  name={`basics.links.${i}.label`}
                  maxLength={240}
                  value={link.label}
                  onChange={(e) =>
                    mutate((data) => {
                      data.basics.links[i].label = e.target.value;
                    })
                  }
                />
              </label>
              <label className="field">
                网址
                <input
                  name={`basics.links.${i}.url`}
                  type="url"
                  placeholder="https://"
                  maxLength={2048}
                  value={link.url}
                  onChange={(e) =>
                    mutate((data) => {
                      data.basics.links[i].url = e.target.value;
                    })
                  }
                />
              </label>
            </div>
            <Remove
              label={`删除链接 ${i + 1}`}
              action={() =>
                mutate((data) => {
                  data.basics.links.splice(i, 1);
                })
              }
            />
          </div>
        ))}
        <button
          type="button"
          className="button ghost"
          disabled={basics.links.length >= 8}
          onClick={() => mutate((data) => data.basics.links.push({ label: "", url: "" }))}
        >
          <Plus size={16} /> 添加链接
        </button>
      </details>
      <DndContext
        id={dndId}
        sensors={sensors}
        collisionDetection={closestCenter}
        onDragEnd={({ active, over }) => {
          if (!over || active.id === over.id) return;
          move(
            content.section_order.indexOf(active.id as Section),
            content.section_order.indexOf(over.id as Section),
          );
        }}
      >
        <SortableContext items={content.section_order} strategy={verticalListSortingStrategy}>
          {content.section_order.map((section) => (
            <SortableSection
              key={section}
              section={section}
              target={target?.path.startsWith(section + ".") ? target : undefined}
              content={content}
              mutate={mutate}
              move={move}
            />
          ))}
        </SortableContext>
      </DndContext>
    </div>
  );
}

export function Appearance({ draft, edit }: { draft: Draft; edit: Edit }) {
  const style = draft.style_config;
  const set = (values: Partial<typeof style>) => edit({ style_config: { ...style, ...values } });
  return (
    <div className="stack">
      <label className="field">
        简历模板
        <select value={draft.template_id} onChange={(e) => edit({ template_id: e.target.value })}>
          {RESUME_TEMPLATES.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </select>
      </label>
      <div className={css.grid}>
        <label className="field">
          正文字体
          <select value={style.font_family} onChange={(e) => set({ font_family: e.target.value })}>
            <option value="noto-sans">思源黑体</option>
            <option value="noto-serif">思源宋体</option>
          </select>
        </label>
        <label className="field">
          主题色
          <input
            type="color"
            value={style.accent_color}
            onChange={(e) => set({ accent_color: e.target.value })}
          />
        </label>
      </div>
      {(
        [
          ["font_size_pt", "字号", 8.8, 14, 0.1, "pt"],
          ["line_height", "行距", 1.15, 1.8, 0.01, "倍"],
          ["page_margin_mm", "页边距", 8, 24, 1, "mm"],
        ] as const
      ).map(([key, label, min, max, step, unit]) => (
        <label key={key} className="field">
          {label} · {style[key]} {unit}
          <input
            type="range"
            value={style[key]}
            min={min}
            max={max}
            step={step}
            onChange={(e) => set({ [key]: Number(e.target.value) })}
          />
        </label>
      ))}
      <label className="row">
        <input
          type="checkbox"
          checked={style.smart_one_page}
          onChange={(e) => set({ smart_one_page: e.target.checked })}
        />{" "}
        智能一页
      </label>
      <p className="muted">内容略长时自动收紧行距和页边距，仍然放不下时保留多页。</p>
    </div>
  );
}
