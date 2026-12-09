"use client";

import {
  Background,
  Controls,
  MarkerType,
  ReactFlow,
  ReactFlowProvider,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import dagre from "dagre";
import React, { useMemo, useState } from "react";

import type { KnowledgeGraph, KnowledgeGraphEdge, KnowledgeGraphNode } from "@/lib/dashboard";

type KnowledgeNodeData = KnowledgeGraphNode["data"];
type KnowledgeFlowNode = Node<KnowledgeNodeData, "knowledge">;
type GraphView = "tree" | "connections";

const NODE_WIDTH = 190;
const NODE_HEIGHT = 82;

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
      <span className="knowledge-node-domain">{data.domain_group}</span>
      <strong>{data.label}</strong>
      <span className="knowledge-node-score-row">
        <i aria-hidden="true" />
        <span>{statusLabels[data.status]}</span>
        <b>{data.score}</b>
      </span>
      <span className="knowledge-node-confidence">置信 {Math.round(data.confidence * 100)}%</span>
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
  graph.setGraph({ rankdir, nodesep: 28, ranksep: 58, marginx: 20, marginy: 24 });
  for (const node of nodes) graph.setNode(node.id, { width: NODE_WIDTH, height: NODE_HEIGHT });
  for (const edge of edges) {
    if (graph.hasNode(edge.source) && graph.hasNode(edge.target)) {
      graph.setEdge(edge.source, edge.target, { weight: Math.max(1, edge.data.weight * 5) });
    }
  }
  dagre.layout(graph);
  return graph;
}

function layoutTreeNodes(
  nodes: KnowledgeGraphNode[],
  edges: KnowledgeGraphEdge[],
): KnowledgeFlowNode[] {
  const groups = [...new Set(nodes.map((node) => node.data.domain_group))].sort((a, b) =>
    a.localeCompare(b, "zh-CN"),
  );
  const cols = Math.min(4, Math.max(2, Math.ceil(Math.sqrt(groups.length))));
  const colWidth = NODE_WIDTH + 34;
  const rowGap = 32;

  const groupLayouts = groups.map((group) => {
    const groupNodes = nodes.filter((node) => node.data.domain_group === group);
    const groupKeys = new Set(groupNodes.map((node) => node.id));
    const graph = makeDagreGraph(
      groupNodes,
      edges.filter((edge) => groupKeys.has(edge.source) && groupKeys.has(edge.target)),
      "TB",
    );
    let minX = Infinity;
    let minY = Infinity;
    let maxY = -Infinity;
    const localNodes = groupNodes.map((node) => {
      const center = graph.node(node.id) as { x: number; y: number };
      const x = center.x - NODE_WIDTH / 2;
      const y = center.y - NODE_HEIGHT / 2;
      minX = Math.min(minX, x);
      minY = Math.min(minY, y);
      maxY = Math.max(maxY, y + NODE_HEIGHT);
      return { node, x, y };
    });
    return {
      height: Math.max(NODE_HEIGHT, maxY - minY),
      localNodes: localNodes.map((item) => ({
        node: item.node,
        x: item.x - minX,
        y: item.y - minY,
      })),
    };
  });

  const rowHeights: number[] = [];
  groupLayouts.forEach((layout, idx) => {
    const row = Math.floor(idx / cols);
    rowHeights[row] = Math.max(rowHeights[row] ?? 0, layout.height);
  });

  const rowOffsets: number[] = [];
  let accY = 0;
  for (let r = 0; r < rowHeights.length; r += 1) {
    rowOffsets[r] = accY;
    accY += rowHeights[r] + rowGap;
  }

  const positioned: KnowledgeFlowNode[] = [];
  groupLayouts.forEach((layout, idx) => {
    const col = idx % cols;
    const row = Math.floor(idx / cols);
    const offsetX = col * colWidth;
    const offsetY = rowOffsets[row];
    for (const item of layout.localNodes) {
      positioned.push({
        id: item.node.id,
        type: "knowledge",
        position: { x: offsetX + item.x, y: offsetY + item.y },
        data: item.node.data,
      });
    }
  });
  return positioned;
}

function layoutConnectionNodes(
  nodes: KnowledgeGraphNode[],
  edges: KnowledgeGraphEdge[],
): KnowledgeFlowNode[] {
  // Partition into connected components so isolated nodes wrap into a balanced grid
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

  const cols = Math.min(4, Math.max(2, Math.ceil(Math.sqrt(components.length))));
  const gapX = 36;
  const gapY = 34;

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
  const nodes = useMemo(
    () =>
      view === "tree"
        ? layoutTreeNodes(graph.nodes, graph.edges)
        : layoutConnectionNodes(graph.nodes, graph.edges),
    [graph.edges, graph.nodes, view],
  );
  const edges: Edge[] = useMemo(
    () =>
      graph.edges.map((edge) => ({
        id: edge.id,
        source: edge.source,
        target: edge.target,
        type: "smoothstep",
        markerEnd: { type: MarkerType.ArrowClosed },
        style: { stroke: "#CBD5E1", strokeWidth: 1.4 },
      })),
    [graph.edges],
  );

  if (graph.nodes.length === 0) {
    return (
      <div className="graph-empty-state">
        <span className="graph-empty-icon">◇</span>
        <strong>你的能力图谱正等待第一条证据</strong>
        <p>完成一次模拟面试，或从简历和资料开始整理准备方向。</p>
      </div>
    );
  }

  return (
    <section aria-label="能力罗盘" className="knowledge-compass">
      <div className="compass-toolbar">
        <div className="compass-title-block">
          <p className="workspace-eyebrow">KNOWLEDGE COMPASS</p>
          <h2>能力罗盘</h2>
        </div>
        <div aria-label="能力图谱视图" className="graph-view-tabs" role="tablist">
          <button
            aria-selected={view === "tree"}
            onClick={() => setView("tree")}
            role="tab"
            type="button"
          >
            分层能力树
          </button>
          <button
            aria-selected={view === "connections"}
            onClick={() => setView("connections")}
            role="tab"
            type="button"
          >
            跨经历关联图
          </button>
        </div>
      </div>
      <div className="compass-summary-row">
        <span>{graph.summary.total} 个能力节点</span>
        <span className="legend-item status-mastered"><i />熟练/掌握 {graph.nodes.filter((n) => n.data.status === "mastered" || n.data.status === "proficient").length}</span>
        <span className="legend-item status-warning"><i />待加强 {graph.summary.at_risk}</span>
        <span className="legend-item status-danger"><i />缺口 {graph.summary.gap}</span>
        <span className="legend-item status-neutral"><i />待评估 {graph.summary.unassessed}</span>
      </div>
      <div className="graph-scroll-region">
        <ReactFlowProvider>
          <div className="knowledge-flow-canvas" style={{ width: "100%" }}>
            <ReactFlow
              key={view}
              attributionPosition="bottom-left"
              edges={edges}
              fitView
              fitViewOptions={{ padding: 0.12, maxZoom: 1.05 }}
              maxZoom={1.5}
              minZoom={0.2}
              nodes={nodes}
              nodeTypes={nodeTypes}
              nodesConnectable={false}
              nodesDraggable={false}
              onNodeClick={(_event, node) => onNodeSelect(node.data.topic_key)}
              proOptions={{ hideAttribution: true }}
            >
              <Background color="#CBD5E1" gap={22} size={1.1} />
              <Controls showInteractive={false} />
            </ReactFlow>
          </div>
        </ReactFlowProvider>
      </div>
    </section>
  );
}

export function KnowledgeCompass(props: KnowledgeCompassProps) {
  return <KnowledgeCompassCanvas {...props} />;
}
