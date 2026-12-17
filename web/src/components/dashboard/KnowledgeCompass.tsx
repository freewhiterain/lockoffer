"use client";
import { useMemo, useState } from "react";
import Link from "next/link";
import { ChevronRight, List, Network, Search } from "lucide-react";
import type { KnowledgeGraph, KnowledgeGraphNode } from "@/lib/types";
import css from "./dashboard.module.css";

const status = {
  at_risk: "薄弱",
  gap: "待补强",
  unassessed: "待评估",
  proficient: "掌握",
  mastered: "熟练",
};
type Point = KnowledgeGraphNode["data"];
function Topic({ item, open }: { item: Point; open: (id: string) => void }) {
  return (
    <button
      type="button"
      data-status={item.status}
      className={css.topic}
      onClick={() => open(item.topic_key)}
    >
      <span className={css.dot} />
      <span>{item.label}</span>
      <strong>{item.status === "unassessed" ? "—" : item.score}</strong>
      <span className={css.label}>{status[item.status]}</span>
      <ChevronRight size={14} />
    </button>
  );
}

export default function KnowledgeCompass({
  graph,
  open,
}: {
  graph: KnowledgeGraph;
  open: (id: string) => void;
}) {
  const [map, setMap] = useState(true),
    [query, setQuery] = useState(""),
    [filter, setFilter] = useState("");
  const [limit, setLimit] = useState(12);
  const points = useMemo(
    () =>
      graph.nodes
        .map((n) => n.data)
        .filter(
          (n) =>
            (!filter || n.status === filter) &&
            (n.domain_group + " " + n.label + " " + n.topic_key)
              .toLowerCase()
              .includes(query.trim().toLowerCase()),
        ),
    [graph, filter, query],
  );
  const visible = points.slice(0, limit);
  const domains = new Map<string, Point[]>();
  for (const point of visible) {
    if (!domains.has(point.domain_group)) domains.set(point.domain_group, []);
    domains.get(point.domain_group)!.push(point);
  }
  return (
    <section id="skills" className={"panel stack " + css.skills}>
      <div className="between">
        <h2>
          能力图谱 <small>{graph.nodes.length} 个考点</small>
        </h2>
        <div className={css.toggle}>
          <button aria-pressed={map} onClick={() => setMap(true)}>
            <Network size={16} />
            图谱
          </button>
          <button aria-pressed={!map} onClick={() => setMap(false)}>
            <List size={16} />
            列表
          </button>
        </div>
      </div>
      {!graph.nodes.length ? (
        <div className="empty">
          <p>练习后可在这里查看掌握程度和评分依据。</p>
          <Link className="button ghost" href="/interviews">
            试一次模拟面试 <ChevronRight size={14} />
          </Link>
        </div>
      ) : (
        <>
          <div className={css.filters}>
            <label>
              <Search size={17} />
              <input
                type="search"
                aria-label="搜索考点"
                placeholder="搜索考点或领域"
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value);
                  setLimit(12);
                }}
              />
            </label>
            <select
              aria-label="按掌握状态筛选"
              value={filter}
              onChange={(e) => {
                setFilter(e.target.value);
                setLimit(12);
              }}
            >
              <option value="">全部状态</option>
              {Object.entries(status).map(([key, name]) => (
                <option key={key} value={key}>
                  {name}
                </option>
              ))}
            </select>
          </div>
          {points.length === 0 ? (
            <p className="empty">没有匹配的考点</p>
          ) : map ? (
            <div className={css.tree}>
              {[...domains].map(([group, items]) => (
                <div key={group} className={css.branch}>
                  <h3>{group || "综合"}</h3>
                  <div>
                    {items.map((item) => (
                      <Topic key={item.topic_key} item={item} open={open} />
                    ))}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className={css.list}>
              {visible.map((item) => (
                <Topic key={item.topic_key} item={item} open={open} />
              ))}
            </div>
          )}
          {points.length > limit && (
            <button
              className="button secondary"
              onClick={() => setLimit((n) => n + 12)}
            >
              查看更多（剩余 {points.length - limit}）
            </button>
          )}
        </>
      )}
    </section>
  );
}
