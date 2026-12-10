"use client";

import {
  Background,
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  ReactFlowProvider,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import dagre from "dagre";
import { ChevronRight, Maximize2, Minimize2, Network, LayoutGrid } from "lucide-react";
import React, { useEffect, useMemo, useState } from "react";

import type { KnowledgeGraph, KnowledgeGraphEdge, KnowledgeGraphNode } from "@/lib/dashboard";

type KnowledgeNodeData = KnowledgeGraphNode["data"];
type KnowledgeFlowNode = Node<KnowledgeNodeData, "knowledge">;
type GraphView = "tree" | "connections";
type MatrixFilter = "all" | "weak" | "strong";

const NODE_WIDTH = 196;
const NODE_HEIGHT = 86;

const statusLabels: Record<KnowledgeNodeData["status"], string> = {
  mastered: "熟练",
  proficient: "掌握",
  at_risk: "待加强",
  gap: "高频缺口",
  unassessed: "待评估",
};

function KnowledgeNodeCard({ data }: NodeProps<KnowledgeFlowNode>) {
  return (
    <div className={`knowledge-node state-${data.status}`}>
      <Handle
        position={Position.Left}
        style={{ opacity: 0, width: 6, height: 6, pointerEvents: "none" }}
        type="target"
      />
      <span className="knowledge-node-domain">{data.domain_group}</span>
      <strong>{data.label}</strong>
      <span className="knowledge-node-score-row">
        <i aria-hidden="true" />
        <span>{statusLabels[data.status]}</span>
        <b>{data.score}</b>
      </span>
      <span className="knowledge-node-confidence">置信 {Math.round(data.confidence * 100)}%</span>
      <Handle
        position={Position.Right}
        style={{ opacity: 0, width: 6, height: 6, pointerEvents: "none" }}
        type="source"
      />
    </div>
  );
}

const nodeTypes = { knowledge: KnowledgeNodeCard };

function makeDagreGraph(
  nodes: KnowledgeGraphNode[],
  edges: KnowledgeGraphEdge[],
  rankdir: "LR" | "TB",
) {
  const graph = new dagre.graphlib.Graph();
  graph.setDefaultEdgeLabel(() => ({}));
  graph.setGraph({ rankdir, nodesep: 34, ranksep: 64, marginx: 16, marginy: 16 });
  for (const node of nodes) graph.setNode(node.id, { width: NODE_WIDTH, height: NODE_HEIGHT });
  for (const edge of edges) {
    if (graph.hasNode(edge.source) && graph.hasNode(edge.target)) {
      graph.setEdge(edge.source, edge.target, { weight: Math.max(1, edge.data.weight * 5) });
    }
  }
  dagre.layout(graph);
  return graph;
}

function layoutConnectionNodes(
  nodes: KnowledgeGraphNode[],
  edges: KnowledgeGraphEdge[],
): KnowledgeFlowNode[] {
  const adjacency = new Map<string, Set<string>>();
  for (const node of nodes) adjacency.set(node.id, new Set());
  for (const edge of edges) {
    if (adjacency.has(edge.source) && adjacency.has(edge.target)) {
      adjacency.get(edge.source)!.add(edge.target);
      adjacency.get(edge.target)!.add(edge.source);
    }
  }
  const visited = new Set<string>();
  const components: KnowledgeGraphNode[][] = [];
  for (const node of nodes) {
    if (visited.has(node.id)) continue;
    const queue = [node.id];
    visited.add(node.id);
    const ids: string[] = [];
    while (queue.length) {
      const current = queue.shift()!;
      ids.push(current);
      for (const next of adjacency.get(current) ?? []) {
        if (!visited.has(next)) {
          visited.add(next);
          queue.push(next);
        }
      }
    }
    components.push(nodes.filter((n) => ids.includes(n.id)));
  }
  components.sort((a, b) => b.length - a.length);

  const cols = Math.min(3, Math.max(2, Math.ceil(Math.sqrt(components.length))));
  const gapX = 44;
  const gapY = 38;

  const compLayouts = components.map((compNodes) => {
    const keys = new Set(compNodes.map((n) => n.id));
    const graph = makeDagreGraph(
      compNodes,
      edges.filter((e) => keys.has(e.source) && keys.has(e.target)),
      "LR",
    );
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    const localNodes = compNodes.map((node) => {
      const center = graph.node(node.id) as { x: number; y: number };
      const x = center.x - NODE_WIDTH / 2;
      const y = center.y - NODE_HEIGHT / 2;
      minX = Math.min(minX, x);
      minY = Math.min(minY, y);
      maxX = Math.max(maxX, x + NODE_WIDTH);
      maxY = Math.max(maxY, y + NODE_HEIGHT);
      return { node, x, y };
    });
    return {
      width: Math.max(NODE_WIDTH, maxX - minX),
      height: Math.max(NODE_HEIGHT, maxY - minY),
      localNodes: localNodes.map((item) => ({
        node: item.node,
        x: item.x - minX,
        y: item.y - minY,
      })),
    };
  });

  const colWidths: number[] = [];
  const rowHeights: number[] = [];
  compLayouts.forEach((layout, idx) => {
    const col = idx % cols;
    const row = Math.floor(idx / cols);
    colWidths[col] = Math.max(colWidths[col] ?? 0, layout.width);
    rowHeights[row] = Math.max(rowHeights[row] ?? 0, layout.height);
  });

  const colOffsets: number[] = [];
  let accX = 0;
  for (let c = 0; c < colWidths.length; c += 1) {
    colOffsets[c] = accX;
    accX += colWidths[c] + gapX;
  }
  const rowOffsets: number[] = [];
  let accY = 0;
  for (let r = 0; r < rowHeights.length; r += 1) {
    rowOffsets[r] = accY;
    accY += rowHeights[r] + gapY;
  }

  const positioned: KnowledgeFlowNode[] = [];
  compLayouts.forEach((layout, idx) => {
    const col = idx % cols;
    const row = Math.floor(idx / cols);
    for (const item of layout.localNodes) {
      positioned.push({
        id: item.node.id,
        type: "knowledge",
        position: { x: colOffsets[col] + item.x, y: rowOffsets[row] + item.y },
        data: item.node.data,
      });
    }
  });
  return positioned;
}

export interface KnowledgeCompassProps {
  graph: KnowledgeGraph;
  onNodeSelect: (topicKey: string) => void;
}

function KnowledgeCompassCanvas({ graph, onNodeSelect }: KnowledgeCompassProps) {
  const [view, setView] = useState<GraphView>("tree");
  const [filter, setFilter] = useState<MatrixFilter>("all");
  const [fullscreen, setFullscreen] = useState(false);

  useEffect(() => {
    if (!fullscreen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setFullscreen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [fullscreen]);

  const connectionNodes = useMemo(
    () => layoutConnectionNodes(graph.nodes, graph.edges),
    [graph.edges, graph.nodes],
  );

  const edges: Edge[] = useMemo(
    () =>
      graph.edges.map((edge) => ({
        id: edge.id,
        source: edge.source,
        target: edge.target,
        type: "smoothstep",
        animated: false,
        markerEnd: { type: MarkerType.ArrowClosed, color: "#9CA3AF" },
        style: { stroke: "#64748b", strokeWidth: 1.8 },
      })),
    [graph.edges],
  );

  const groupedDomains = useMemo(() => {
    const filtered = graph.nodes.filter((node) => {
      if (filter === "weak") return node.data.status === "gap" || node.data.status === "at_risk";
      if (filter === "strong") return node.data.status === "mastered" || node.data.status === "proficient";
      return true;
    });
    const map = new Map<string, KnowledgeGraphNode[]>();
    for (const node of filtered) {
      const group = node.data.domain_group || "综合能力";
      const list = map.get(group) ?? [];
      list.push(node);
      map.set(group, list);
    }
    return [...map.entries()].sort(([a], [b]) => a.localeCompare(b, "zh-CN"));
  }, [filter, graph.nodes]);

  if (graph.nodes.length === 0) {
    return (
      <div className="graph-empty-state">
        <span className="graph-empty-icon">◇</span>
        <strong>你的能力图谱正等待第一条证据</strong>
        <p>完成一次模拟面试，或从简历和资料开始整理准备方向。</p>
      </div>
    );
  }

  const masteredOrProficientCount = graph.nodes.filter(
    (n) => n.data.status === "mastered" || n.data.status === "proficient",
  ).length;

  const renderGraphCanvas = (isExpanded: boolean) => (
    <ReactFlowProvider>
      <div className={isExpanded ? "knowledge-flow-canvas is-fullscreen" : "knowledge-flow-canvas"}>
        <ReactFlow
          key={isExpanded ? "graph-full" : "graph-inline"}
          attributionPosition="bottom-left"
          edges={edges}
          fitView
          fitViewOptions={{ padding: isExpanded ? 0.22 : 0.16, maxZoom: isExpanded ? 0.9 : 1.05 }}
          maxZoom={1.6}
          minZoom={0.25}
          nodes={connectionNodes}
          nodeTypes={nodeTypes}
          nodesConnectable={false}
          nodesDraggable={false}
          onInit={(instance) => {
            if (isExpanded) {
              requestAnimationFrame(() => {
                window.setTimeout(() => instance.fitView({ padding: 0.22, maxZoom: 0.9 }), 120);
                window.setTimeout(() => instance.fitView({ padding: 0.22, maxZoom: 0.9 }), 280);
              });
            }
          }}
          onNodeClick={(_event, node) => {
            setFullscreen(false);
            onNodeSelect(node.data.topic_key);
          }}
          proOptions={{ hideAttribution: true }}
        >
          <Background color="#D1D5DB" gap={22} size={1} />
          <Controls showFitView={false} showInteractive={false} />
        </ReactFlow>
      </div>
    </ReactFlowProvider>
  );

  return (
    <section aria-label="能力罗盘" className="knowledge-compass">
      <div className="compass-toolbar">
        <div className="compass-title-block">
          <p className="workspace-eyebrow">能力罗盘</p>
          <h2>考点掌握分布与关联</h2>
        </div>
        <div className="compass-toolbar-right">
          <div aria-label="能力图谱视图" className="graph-view-tabs" role="tablist">
            <button
              aria-selected={view === "tree"}
              onClick={() => setView("tree")}
              role="tab"
              type="button"
            >
              <LayoutGrid size={13} />
              分层能力树
            </button>
            <button
              aria-selected={view === "connections"}
              onClick={() => setView("connections")}
              role="tab"
              type="button"
            >
              <Network size={13} />
              跨经历关联图
            </button>
          </div>
          {view === "connections" && (
            <button
              aria-label="全屏查看关联图谱"
              className="compass-expand-button"
              onClick={() => setFullscreen(true)}
              type="button"
            >
              <Maximize2 size={13} />
              全屏查看
            </button>
          )}
        </div>
      </div>

      <div className="compass-meta-bar">
        <div className="compass-summary-row">
          <span>共 {graph.summary.total} 个考点</span>
          <span className="legend-item status-mastered"><i />熟练/掌握 {masteredOrProficientCount}</span>
          <span className="legend-item status-warning"><i />待加强 {graph.summary.at_risk}</span>
          <span className="legend-item status-danger"><i />缺口 {graph.summary.gap}</span>
          <span className="legend-item status-neutral"><i />待评估 {graph.summary.unassessed}</span>
        </div>

        {view === "tree" ? (
          <div className="compass-filter-pills" role="group" aria-label="按掌握状态筛选">
            <button aria-pressed={filter === "all"} onClick={() => setFilter("all")} type="button">全部</button>
            <button aria-pressed={filter === "weak"} onClick={() => setFilter("weak")} type="button">需补强</button>
            <button aria-pressed={filter === "strong"} onClick={() => setFilter("strong")} type="button">已熟练</button>
          </div>
        ) : (
          <span className="compass-mode-hint">连线表示考点间的关联与前置依赖，点击任意节点查看证据</span>
        )}
      </div>

      {view === "tree" ? (
        <div className="compass-matrix-scroll">
          {groupedDomains.length ? (
            <div className="compass-domain-grid">
              {groupedDomains.map(([domain, items]) => (
                <div className="compass-domain-group" key={domain}>
                  <div className="compass-domain-header">
                    <span>{domain}</span>
                    <small>{items.length}</small>
                  </div>
                  <div className="compass-domain-items">
                    {items.map((node) => {
                      const d = node.data;
                      return (
                        <button
                          className={`compass-skill-row state-${d.status}`}
                          key={node.id}
                          onClick={() => onNodeSelect(d.topic_key)}
                          type="button"
                        >
                          <div className="compass-skill-top">
                            <strong>{d.label}</strong>
                            <span className={`compass-status-pill state-${d.status}`}>
                              {statusLabels[d.status]}
                            </span>
                          </div>
                          <div className="compass-skill-bottom">
                            <div className="compass-skill-bar">
                              <span style={{ width: `${Math.max(4, Math.min(100, d.score))}%` }} />
                            </div>
                            <span className="compass-skill-score">{d.score} 分</span>
                            <ChevronRight size={13} className="compass-skill-chevron" />
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <p className="compass-filter-empty">当前筛选条件下暂无考点。</p>
          )}
        </div>
      ) : (
        <div className="graph-scroll-region">{renderGraphCanvas(false)}</div>
      )}

      {fullscreen && (
        <div
          aria-label="能力关联图谱全屏视图"
          aria-modal="true"
          className="compass-fullscreen-backdrop"
          onClick={() => setFullscreen(false)}
          role="dialog"
        >
          <div className="compass-fullscreen-dialog" onClick={(event) => event.stopPropagation()}>
            <header className="compass-fullscreen-header">
              <div>
                <strong>跨经历能力关联图谱</strong>
                <span>共 {graph.summary.total} 个能力节点 · {graph.edges.length} 条关联边 · 点击节点查看原始证据</span>
              </div>
              <button
                aria-label="退出全屏"
                className="button button-secondary"
                onClick={() => setFullscreen(false)}
                type="button"
              >
                <Minimize2 size={14} /> 退出全屏
              </button>
            </header>
            <div className="compass-fullscreen-body">{renderGraphCanvas(true)}</div>
          </div>
        </div>
      )}
    </section>
  );
}

export function KnowledgeCompass(props: KnowledgeCompassProps) {
  return <KnowledgeCompassCanvas {...props} />;
}
