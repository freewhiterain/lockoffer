"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Background, Controls, Handle, Position, ReactFlow, ReactFlowProvider, type Edge, type Node, useReactFlow } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import dagre from "dagre";
import { Expand, GitBranch, Layers3 } from "lucide-react";
import Modal from "@/components/ui/Modal";
import CircleBadge from "@/components/ui/CircleBadge";
import { Button } from "@/components/ui/Primitives";
import { topicLabel } from "@/lib/format";
import type { KnowledgeGraph, KnowledgeGraphNode } from "@/lib/types";
import NodeInspectorDrawer from "./NodeInspectorDrawer";

const statusText: Record<string, string> = { mastered: "熟练", proficient: "掌握", at_risk: "待加强", gap: "高频缺口", unassessed: "待评估" };
const statusTone: Record<string, string> = { mastered: "bg-emerald-50 text-emerald-700", proficient: "bg-teal-50 text-teal-800", at_risk: "bg-amber-50 text-amber-800", gap: "bg-rose-50 text-rose-700", unassessed: "bg-slate-100 text-slate-500" };
type GraphNode = Node<KnowledgeGraphNode["data"], "knowledge">;

function KnowledgeNode({ data }: { data: KnowledgeGraphNode["data"] }) {
  return <div className="relative w-[196px] rounded-2xl border border-slate-200 bg-white p-3.5 shadow-[0_8px_24px_-16px_rgba(15,61,62,.4)]">
    <Handle type="target" position={Position.Left} style={{ opacity: 0 }} />
    <div className="flex items-start justify-between gap-2"><span className="line-clamp-2 text-sm font-semibold leading-5 text-slate-800">{data.label || topicLabel(data.topic_key)}</span><span className={`shrink-0 rounded-full px-2 py-1 text-[10px] font-medium ${statusTone[data.status] ?? statusTone.unassessed}`}>{statusText[data.status] ?? "待评估"}</span></div>
    <div className="mt-3 flex items-center justify-between text-xs text-slate-500"><span>{data.domain_group}</span><span className="font-semibold tabular-nums text-[#0F3D3E]">{Math.round(data.score)}分</span></div>
    <div className="mt-2 h-1 overflow-hidden rounded-full bg-slate-100"><div className="h-full rounded-full bg-teal-500" style={{ width: `${Math.max(0, Math.min(100, data.score))}%` }} /></div>
    <Handle type="source" position={Position.Right} style={{ opacity: 0 }} />
  </div>;
}
const nodeTypes = { knowledge: KnowledgeNode };

function graphLayout(graph: KnowledgeGraph): { nodes: GraphNode[]; edges: Edge[] } {
  const NODE_W = 196;
  const NODE_H = 92;
  const GAP_X = 40;
  const GAP_Y = 32;

  const nodeMap = new Map(graph.nodes.map((n) => [n.id, n]));
  const adj = new Map<string, Set<string>>();
  graph.nodes.forEach((n) => adj.set(n.id, new Set()));
  graph.edges.forEach((e) => {
    if (nodeMap.has(e.source) && nodeMap.has(e.target)) {
      adj.get(e.source)?.add(e.target);
      adj.get(e.target)?.add(e.source);
    }
  });

  const visited = new Set<string>();
  const connectedComponents: KnowledgeGraphNode[][] = [];
  const singletons: KnowledgeGraphNode[] = [];

  for (const node of graph.nodes) {
    if (visited.has(node.id)) continue;
    const comp: KnowledgeGraphNode[] = [];
    const queue = [node.id];
    visited.add(node.id);
    while (queue.length > 0) {
      const curr = queue.shift()!;
      const item = nodeMap.get(curr);
      if (item) comp.push(item);
      for (const nxt of adj.get(curr) ?? []) {
        if (!visited.has(nxt)) {
          visited.add(nxt);
          queue.push(nxt);
        }
      }
    }
    if (comp.length > 1) connectedComponents.push(comp);
    else if (comp.length === 1) singletons.push(comp[0]);
  }

  const placedNodes: GraphNode[] = [];
  let cursorY = 20;

  // Lay out connected components first across the top using dagre LR
  let rowX = 20;
  let rowMaxH = 0;
  const MAX_ROW_W = 920;

  for (const comp of connectedComponents) {
    const compIds = new Set(comp.map((n) => n.id));
    const g = new dagre.graphlib.Graph();
    g.setDefaultEdgeLabel(() => ({}));
    g.setGraph({ rankdir: "LR", nodesep: 32, ranksep: 88, marginx: 0, marginy: 0 });
    comp.forEach((n) => g.setNode(n.id, { width: NODE_W, height: NODE_H }));
    graph.edges.forEach((e) => {
      if (compIds.has(e.source) && compIds.has(e.target)) g.setEdge(e.source, e.target);
    });
    dagre.layout(g);

    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (const n of comp) {
      const p = g.node(n.id);
      minX = Math.min(minX, p.x - NODE_W / 2);
      minY = Math.min(minY, p.y - NODE_H / 2);
      maxX = Math.max(maxX, p.x + NODE_W / 2);
      maxY = Math.max(maxY, p.y + NODE_H / 2);
    }
    const compW = maxX - minX;
    const compH = maxY - minY;

    if (rowX > 20 && rowX + compW > MAX_ROW_W) {
      cursorY += rowMaxH + GAP_Y + 12;
      rowX = 20;
      rowMaxH = 0;
    }

    for (const n of comp) {
      const p = g.node(n.id);
      placedNodes.push({
        id: n.id,
        type: "knowledge",
        data: n.data,
        position: {
          x: rowX + (p.x - NODE_W / 2 - minX),
          y: cursorY + (p.y - NODE_H / 2 - minY),
        },
      });
    }
    rowX += compW + GAP_X + 20;
    rowMaxH = Math.max(rowMaxH, compH);
  }

  if (connectedComponents.length > 0) {
    cursorY += rowMaxH + GAP_Y + 16;
  }

  // Pack standalone topic nodes cleanly into a compact 4-column grid
  const cols = singletons.length <= 3 ? Math.max(1, singletons.length) : 4;
  singletons.forEach((n, index) => {
    const col = index % cols;
    const row = Math.floor(index / cols);
    placedNodes.push({
      id: n.id,
      type: "knowledge",
      data: n.data,
      position: {
        x: 20 + col * (NODE_W + GAP_X),
        y: cursorY + row * (NODE_H + GAP_Y),
      },
    });
  });

  return {
    nodes: placedNodes,
    edges: graph.edges.map((edge) => ({
      id: edge.id,
      source: edge.source,
      target: edge.target,
      type: "smoothstep",
      animated: false,
      style: { stroke: "#5c948c", strokeWidth: 1.75 },
      label: edge.type === "shared_factor" ? "共同因素" : undefined,
      labelStyle: { fill: "#4b6b66", fontSize: 10, fontWeight: 500 },
      labelBgStyle: { fill: "#f6f8f7" },
    })),
  };
}

function FlowCanvas({ graph, onSelect, fullscreen = false }: { graph: KnowledgeGraph; onSelect: (key: string) => void; fullscreen?: boolean }) {
  const flow = useReactFlow();
  const layout = useMemo(() => graphLayout(graph), [graph]);
  useEffect(() => { const timer = window.setTimeout(() => flow.fitView({ padding: fullscreen ? 0.22 : 0.12, maxZoom: fullscreen ? 0.9 : 0.8, duration: 250 }), 120); return () => window.clearTimeout(timer); }, [flow, fullscreen, layout]);
  return <div className={`h-full w-full ${fullscreen ? "bg-[#f7faf8]" : "bg-[#f7faf8]"}`}><ReactFlow nodes={layout.nodes} edges={layout.edges} nodeTypes={nodeTypes} onNodeClick={(_, node) => onSelect(node.data.topic_key)} fitView fitViewOptions={{ padding: 0.22, maxZoom: 0.9 }} minZoom={0.2} maxZoom={1.2} proOptions={{ hideAttribution: true }}><Background color="#dce8e4" gap={22} size={1} /><Controls position="bottom-right" showInteractive={false} /></ReactFlow></div>;
}

export default function KnowledgeCompass({ graph }: { graph: KnowledgeGraph }) {
  const [mode, setMode] = useState<"tree" | "graph">("tree");
  const [filter, setFilter] = useState<"all" | "reinforce" | "mastered">("all");
  const [selected, setSelected] = useState<string | null>(null);
  const [fullscreen, setFullscreen] = useState(false);
  const groups = useMemo(() => Object.entries(graph.nodes.reduce<Record<string, KnowledgeGraphNode[]>>((acc, node) => { (acc[node.data.domain_group] ??= []).push(node); return acc; }, {})), [graph]);
  const visible = (n: KnowledgeGraphNode) => filter === "all" || (filter === "reinforce" ? ["at_risk", "gap", "unassessed"].includes(n.data.status) : ["mastered", "proficient"].includes(n.data.status));
  const openNode = useCallback((key: string) => setSelected(key), []);
  return <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm shadow-slate-900/[.02]">
    <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-4"><div><div className="flex items-center gap-2"><span className="flex h-8 w-8 items-center justify-center rounded-xl bg-teal-50 text-teal-700"><Layers3 size={16} /></span><h2 className="text-base font-semibold text-slate-900">能力罗盘</h2></div><p className="mt-1 pl-10 text-xs text-slate-500">从每次练习与复盘中，持续看见自己的能力变化</p></div><div className="flex items-center gap-2"><div className="flex rounded-xl border border-slate-200 bg-slate-50 p-1"><button onClick={() => setMode("tree")} className={`rounded-lg px-3 py-1.5 text-xs ${mode === "tree" ? "bg-white font-semibold text-[#0F3D3E] shadow-sm" : "text-slate-500"}`}><span className="inline-flex items-center gap-1.5"><Layers3 size={13} />分层能力树</span></button><button onClick={() => setMode("graph")} className={`rounded-lg px-3 py-1.5 text-xs ${mode === "graph" ? "bg-white font-semibold text-[#0F3D3E] shadow-sm" : "text-slate-500"}`}><span className="inline-flex items-center gap-1.5"><GitBranch size={13} />跨经历关联图</span></button></div>{mode === "graph" && <Button variant="secondary" size="sm" onClick={() => setFullscreen(true)}><Expand size={13} />全屏查看</Button>}</div></div>
    {mode === "tree" ? (
      <div className="p-5">
        <div className="mb-4 flex flex-wrap items-center gap-2">
          {[["all", "全部"], ["reinforce", "需补强"], ["mastered", "已熟练"]].map(([key, label]) => (
            <button
              key={key}
              onClick={() => setFilter(key as typeof filter)}
              className={`rounded-full px-3 py-1.5 text-xs ${filter === key ? "bg-[#0F3D3E] text-white" : "bg-slate-100 text-slate-600 hover:bg-slate-200"}`}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="grid gap-3.5 md:grid-cols-2 xl:grid-cols-3">
          {groups.map(([group, nodes]) => {
            const items = nodes.filter(visible);
            if (!items.length) return null;
            return (
              <div key={group} className="rounded-xl border border-slate-100 bg-slate-50/50 p-3.5">
                <div className="mb-2.5 flex items-center gap-2">
                  <CircleBadge value={items.length} tone="teal" />
                  <h3 className="truncate text-sm font-semibold text-slate-700">{group}</h3>
                </div>
                <div className="space-y-2">
                  {items.map(({ id, data }) => (
                    <button
                      key={id}
                      onClick={() => openNode(data.topic_key)}
                      className="w-full rounded-xl border border-slate-200/90 bg-white p-3 text-left transition hover:border-teal-300 hover:bg-[#fbfdfc]"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <span className="text-sm font-medium text-slate-800">{data.label || topicLabel(data.topic_key)}</span>
                        <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ${statusTone[data.status] ?? statusTone.unassessed}`}>
                          {statusText[data.status] ?? "待评估"}
                        </span>
                      </div>
                      <div className="mt-2.5 flex items-center justify-between text-xs text-slate-400">
                        <span>掌握度</span>
                        <span className="font-semibold tabular-nums text-slate-600">{Math.round(data.score)}%</span>
                      </div>
                      <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-slate-100">
                        <div className="h-full rounded-full bg-teal-500" style={{ width: `${Math.max(0, Math.min(100, data.score))}%` }} />
                      </div>
                    </button>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    ) : <div className="h-[460px] p-3"><ReactFlowProvider><FlowCanvas graph={graph} onSelect={openNode} /></ReactFlowProvider></div>}
    <NodeInspectorDrawer topicKey={selected} onClose={() => setSelected(null)} />
    <Modal open={fullscreen} title="跨经历关联图" subtitle="点击任一节点，查看能力详情" onClose={() => setFullscreen(false)} maxWidthClass="max-w-6xl" footer={<Button variant="secondary" onClick={() => setFullscreen(false)}>完成</Button>}><div className="h-[68vh] min-h-[420px] overflow-hidden rounded-xl border border-slate-100"><ReactFlowProvider><FlowCanvas graph={graph} onSelect={openNode} fullscreen /></ReactFlowProvider></div></Modal>
  </section>;
}
