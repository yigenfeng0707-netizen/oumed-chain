"use client";

/**
 * 本体力导向图（复用组件）：患者跨域图谱 / HPCV 居民专病链图 / 邻接查询结果共用。
 * 节点着色沿用 CDM 对象类型色板；无数据时展示空态。
 */

import { useMemo } from "react";
import ReactEChartsCore from "echarts-for-react/lib/core";
import * as echarts from "echarts/core";
import { GraphChart } from "echarts/charts";
import { TooltipComponent, LegendComponent } from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import type { OntologyGraphEdge, OntologyGraphNode } from "@/lib/api";

echarts.use([GraphChart, TooltipComponent, LegendComponent, CanvasRenderer]);

// 对象类型 → 展示色（与目录页共用口径；HPCV 7 类节点在册）
export const TYPE_COLORS: Record<string, string> = {
  patient: "#0ea5e9", hospital: "#6366f1", encounter: "#f59e0b", condition: "#f97316",
  medication: "#10b981", observation: "#14b8a6", eeg_session: "#8b5cf6",
  imaging_study: "#d946ef", cancer_assessment: "#ec4899", archive_document: "#64748b",
  archive_record: "#475569", archive_attachment: "#94a3b8", coverage: "#0284c7",
  authorization: "#22c55e", policy: "#a16207", data_product: "#2563eb",
  transaction: "#7c3aed", payment_order: "#059669", federation_job: "#dc2626",
  federated_node: "#b45309", propagation_event: "#475569",
  // HPCV-GV1.0 专病队列
  cohort_resident: "#0d9488", screening_visit: "#14b8a6", endoscopy_exam: "#f43f5e",
  eradication_treatment: "#059669", referral_followup: "#0891b2", cohort_label: "#7c3aed",
  hpcv_cohort: "#0f766e",
};

export default function OntologyGraph({
  nodes,
  edges,
  height = 420,
}: {
  nodes: OntologyGraphNode[];
  edges: OntologyGraphEdge[];
  height?: number;
}) {
  const option = useMemo(() => {
    if (!nodes.length) return null;
    const categories = Array.from(new Set(nodes.map((n) => n.object)));
    return {
      tooltip: {
        formatter: (p: { data?: { tip?: { object_label: string; summary: string; label: string } } }) => {
          const t = p.data?.tip;
          return t ? `<b>${t.object_label}</b><br/>${t.summary || t.label}` : "";
        },
      },
      legend: [{
        data: categories.map((c) => nodes.find((n) => n.object === c)?.object_label || c),
        textStyle: { fontSize: 11 },
      }],
      series: [{
        type: "graph", layout: "force", roam: true, draggable: true,
        force: { repulsion: 220, edgeLength: 90, gravity: 0.08 },
        categories: categories.map((c) => ({
          name: nodes.find((n) => n.object === c)?.object_label || c,
          itemStyle: { color: TYPE_COLORS[c] || "#64748b" },
        })),
        nodes: nodes.map((n) => ({
          id: n.id,
          name: n.label,
          category: categories.indexOf(n.object),
          symbolSize: n.object === "patient" || n.object === "cohort_resident" ? 46 : 26,
          value: n.summary,
          label: { show: n.object === "patient" || n.object === "cohort_resident" || nodes.length < 40 },
          itemStyle: { color: TYPE_COLORS[n.object] || "#64748b" },
          tip: n,
        })),
        edges: edges.map((e) => ({
          source: e.source,
          target: e.target,
          lineStyle: { color: "#cbd5e1", width: 1.2, curveness: 0.15 },
        })),
        emphasis: { focus: "adjacency", lineStyle: { width: 3 } },
      }],
    };
  }, [nodes, edges]);

  if (!option) {
    return (
      <div className="flex h-40 items-center justify-center rounded-xl border border-dashed border-slate-200 text-sm text-slate-400">
        暂无图数据
      </div>
    );
  }
  return <ReactEChartsCore echarts={echarts} option={option} style={{ height }} notMerge />;
}
