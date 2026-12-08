"use client";

/**
 * CDM 本体与变更传播（P0-1/P0-3 · 对标 NHS Foundry Ontology）
 *
 * NHS FDP 第一课：先统一数据模型，再谈应用繁荣。本页呈现：
 * - CDM 对象目录：全平台同一套定义（对象/属性/权威源表/关系边）
 * - 患者跨域图谱：一名患者横跨就诊/用药/影像/档案/授权的完整图景
 * - 变更传播演示：业务变更沿关系边联动（对标"场次取消→等待名单/床位联动"），事件入存证链
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { motion } from "framer-motion";
import { Boxes, GitBranch, Loader2, Play, Radio, ShieldCheck, Sparkles, UserRoundSearch } from "lucide-react";
import ReactEChartsCore from "echarts-for-react/lib/core";
import * as echarts from "echarts/core";
import { GraphChart } from "echarts/charts";
import { TooltipComponent, LegendComponent } from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import { BrandedPageHeader } from "@/components/branded-page-header";
import { useUser } from "@/lib/user-context";
import {
  askDataChain,
  executePropagation,
  getEvidenceReport,
  getLighthouse,
  getOntologyObjectDetail,
  getOntologyObjects,
  getOntologyPatientGraph,
  getPropagationRules,
  getWritebackLevels,
  listPropagationEvents,
  type EvidenceItem,
  type LighthouseScenario,
  type OntologyObject,
  type OntologyPatientGraph,
  type PropagationEventDetail,
  type PropagationRule,
  type WritebackLevel,
} from "@/lib/api";
import { cn } from "@/lib/utils";

echarts.use([GraphChart, TooltipComponent, LegendComponent, CanvasRenderer]);

// 对象类型 → 展示色（图谱与目录共用）
const TYPE_COLORS: Record<string, string> = {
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

const ACTION_STYLE: Record<string, string> = {
  update: "bg-emerald-100 text-emerald-700 border-emerald-200",
  flag_review: "bg-amber-100 text-amber-700 border-amber-200",
  notify: "bg-sky-100 text-sky-700 border-sky-200",
};

const DEFAULT_EVENT = "encounter.cancelled";

export default function OntologyPage() {
  const { userId, currentUser } = useUser();
  const [objects, setObjects] = useState<OntologyObject[]>([]);
  const [relationCount, setRelationCount] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<Awaited<ReturnType<typeof getOntologyObjectDetail>>>(null);
  const [graph, setGraph] = useState<OntologyPatientGraph | null>(null);
  const [graphLoading, setGraphLoading] = useState(false);
  const [rules, setRules] = useState<PropagationRule[]>([]);
  const [eventType, setEventType] = useState(DEFAULT_EVENT);
  const [sourceRef, setSourceRef] = useState("11");
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<PropagationEventDetail | null>(null);
  const [events, setEvents] = useState<PropagationEventDetail[]>([]);
  const [question, setQuestion] = useState("三家医院的纳入标准有什么差异？");
  const [asking, setAsking] = useState(false);
  const [askResult, setAskResult] = useState<Awaited<ReturnType<typeof askDataChain>>>(null);
  const [writeback, setWriteback] = useState<{ levels: Record<string, string>; agents: WritebackLevel[]; summary: Record<string, number> } | null>(null);
  const [lighthouse, setLighthouse] = useState<{ scenarios: LighthouseScenario[]; caveat: string } | null>(null);
  const [evidence, setEvidence] = useState<{ version: string; updated_at: string; principles: string[]; items: EvidenceItem[] } | null>(null);

  const EXAMPLE_QUESTIONS = [
    "三家医院的纳入标准有什么差异？",
    "心衰队列的建模人群差异",
    "数据产品成交情况怎么样",
    "患者的跨域就医轨迹",
    "数据授权覆盖情况",
  ];

  useEffect(() => {
    getOntologyObjects().then((d) => {
      if (d) { setObjects(d.objects); setRelationCount(d.relation_count); }
    });
    getPropagationRules().then((d) => d && setRules(d));
    listPropagationEvents().then((d) => d && setEvents(d));
    getWritebackLevels().then((d) => d && setWriteback(d));
    getLighthouse().then((d) => d && setLighthouse(d));
    getEvidenceReport().then((d) => d && setEvidence(d));
  }, []);

  const loadGraph = useCallback(async () => {
    setGraphLoading(true);
    try {
      const g = await getOntologyPatientGraph(userId);
      setGraph(g);
    } finally {
      setGraphLoading(false);
    }
  }, [userId]);

  async function openDetail(key: string) {
    setSelected(key);
    setDetail(await getOntologyObjectDetail(key));
  }

  async function runPropagation() {
    setRunning(true);
    setResult(null);
    try {
      const payload =
        eventType === "patient.transferred" ? { to_hospital_id: Number(2) } : {};
      const r = await executePropagation(eventType, sourceRef, payload);
      if (r) setResult(r);
      const list = await listPropagationEvents();
      if (list) setEvents(list);
    } finally {
      setRunning(false);
    }
  }

  async function runAsk() {
    if (!question.trim()) return;
    setAsking(true);
    setAskResult(null);
    try {
      setAskResult(await askDataChain(question));
    } finally {
      setAsking(false);
    }
  }

  const graphOption = useMemo(() => {
    if (!graph || !graph.nodes.length) return null;
    const categories = Array.from(new Set(graph.nodes.map((n) => n.object)));
    const nodes = graph.nodes.map((n) => ({
      id: n.id,
      name: n.label,
      category: categories.indexOf(n.object),
      symbolSize: n.object === "patient" ? 46 : 26,
      value: n.summary,
      label: { show: n.object === "patient" || graph.nodes.length < 40 },
      itemStyle: { color: TYPE_COLORS[n.object] || "#64748b" },
      tip: n,
    }));
    const edges = graph.edges.map((e) => ({
      source: e.source,
      target: e.target,
      lineStyle: { color: "#cbd5e1", width: 1.2, curveness: 0.15 },
    }));
    return {
      tooltip: {
        formatter: (p: { data?: { tip?: { object_label: string; summary: string; label: string } } }) => {
          const t = p.data?.tip;
          return t ? `<b>${t.object_label}</b><br/>${t.summary || t.label}` : "";
        },
      },
      legend: [{ data: categories.map((c) => graph.nodes.find((n) => n.object === c)?.object_label || c),
                 textStyle: { fontSize: 11 } }],
      series: [{
        type: "graph", layout: "force", roam: true, draggable: true,
        force: { repulsion: 220, edgeLength: 90, gravity: 0.08 },
        categories: categories.map((c) => ({
          name: graph.nodes.find((n) => n.object === c)?.object_label || c,
          itemStyle: { color: TYPE_COLORS[c] || "#64748b" },
        })),
        nodes, edges,
        emphasis: { focus: "adjacency", lineStyle: { width: 3 } },
      }],
    };
  }, [graph]);

  const rule = rules.find((r) => r.event_type === eventType);

  return (
    <div className="space-y-6">
      <BrandedPageHeader
        title="CDM 本体与变更传播"
        badge="数据底座"
        description={
          <>
            对标 NHS FDP Foundry Ontology：<b>先统一数据模型，再谈应用繁荣</b>。
            全平台 {objects.length} 个统一对象 · {relationCount} 条关系边 · 变更沿边传播并入存证链。
          </>
        }
      />

      {/* 对象目录 */}
      <section className="rounded-2xl border border-sky-100 bg-white/90 p-5 shadow-sm">
        <div className="mb-3 flex items-center gap-2">
          <Boxes className="h-4 w-4 text-sky-600" />
          <h2 className="text-base font-semibold text-slate-800">CDM 对象目录</h2>
          <span className="text-xs text-slate-400">点击对象查看统一属性定义与权威来源</span>
        </div>
        <div className="grid grid-cols-2 gap-2 md:grid-cols-4 lg:grid-cols-6">
          {objects.map((o) => (
            <button
              key={o.key}
              onClick={() => openDetail(o.key)}
              className={cn(
                "rounded-xl border p-3 text-left transition hover:shadow-md",
                selected === o.key ? "border-sky-400 bg-sky-50" : "border-slate-100 bg-white",
              )}
            >
              <div className="flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 shrink-0 rounded-full"
                      style={{ background: TYPE_COLORS[o.key] || "#64748b" }} />
                <span className="truncate text-sm font-medium text-slate-700">{o.label}</span>
              </div>
              <div className="mt-1 text-lg font-bold text-slate-800">{o.count}</div>
              <div className="truncate text-[10px] text-slate-400">
                {o.primary_tables.length ? o.primary_tables.join(" · ") : o.kind === "external" ? "外部源" : "派生"}
              </div>
            </button>
          ))}
        </div>

        {detail && (
          <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }}
                      className="mt-4 rounded-xl border border-sky-100 bg-sky-50/50 p-4">
            <div className="mb-2 flex flex-wrap items-center gap-2">
              <span className="text-sm font-semibold text-slate-800">{detail.label}</span>
              <span className="rounded-full bg-white px-2 py-0.5 text-[10px] text-slate-500 border border-slate-200">
                {detail.kind}
              </span>
              <span className="text-xs text-slate-500">{detail.description}</span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="text-slate-400">
                  <tr><th className="py-1 pr-3">属性</th><th className="pr-3">类型</th><th className="pr-3">权威来源</th></tr>
                </thead>
                <tbody>
                  {detail.attributes.map((a) => (
                    <tr key={a.name} className="border-t border-sky-100/70">
                      <td className="py-1 pr-3 font-medium text-slate-700">{a.label}<span className="ml-1 text-slate-400">{a.name}</span></td>
                      <td className="pr-3 text-slate-500">{a.dtype}</td>
                      <td className="pr-3 font-mono text-[10px] text-cyan-700">{a.source}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {(detail.relations_out.length > 0 || detail.relations_in.length > 0) && (
              <div className="mt-2 flex flex-wrap gap-1.5">
                {detail.relations_out.map((r) => (
                  <span key={r.key} className="rounded-full border border-orange-200 bg-white px-2 py-0.5 text-[10px] text-orange-700">
                    → {r.label} {r.cardinality}
                  </span>
                ))}
                {detail.relations_in.map((r) => (
                  <span key={r.key} className="rounded-full border border-slate-200 bg-white px-2 py-0.5 text-[10px] text-slate-600">
                    ← {r.label} {r.cardinality}
                  </span>
                ))}
              </div>
            )}
          </motion.div>
        )}
      </section>

      {/* 患者跨域图谱 */}
      <section className="rounded-2xl border border-sky-100 bg-white/90 p-5 shadow-sm">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <UserRoundSearch className="h-4 w-4 text-sky-600" />
          <h2 className="text-base font-semibold text-slate-800">患者跨域图谱</h2>
          <span className="text-xs text-slate-400">
            「急诊医生能看到患者在另一机构的完整图景」——就诊/用药/影像/档案/授权统一视图
          </span>
          <button
            onClick={loadGraph}
            disabled={graphLoading}
            className="ml-auto flex items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-700 disabled:opacity-50"
          >
            {graphLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
            加载 {currentUser.name} 的图谱
          </button>
        </div>
        {graph ? (
          <>
            <ReactEChartsCore echarts={echarts} option={graphOption!} style={{ height: 420 }} notMerge />
            <div className="mt-2 flex flex-wrap gap-1.5 text-[10px] text-slate-500">
              {Object.entries(graph.counts).map(([k, v]) => (
                <span key={k} className="rounded-full border border-slate-200 bg-white px-2 py-0.5">
                  {k} · {v}
                </span>
              ))}
            </div>
          </>
        ) : (
          <div className="flex h-40 items-center justify-center rounded-xl border border-dashed border-slate-200 text-sm text-slate-400">
            点击「加载图谱」查看当前用户的跨域关联
          </div>
        )}
      </section>

      {/* 变更传播演示 */}
      <section className="rounded-2xl border border-sky-100 bg-white/90 p-5 shadow-sm">
        <div className="mb-3 flex items-center gap-2">
          <Radio className="h-4 w-4 text-sky-600" />
          <h2 className="text-base font-semibold text-slate-800">变更传播演示</h2>
          <span className="text-xs text-slate-400">
            对标 NHS「手术室场次取消 → 等待名单/床位/排班联动」：变更沿 CDM 关系边传播，事件入存证链
          </span>
        </div>
        <div className="grid gap-3 lg:grid-cols-5">
          <div className="space-y-2 lg:col-span-2">
            <div className="space-y-1.5">
              {rules.map((r) => (
                <button
                  key={r.event_type}
                  onClick={() => { setEventType(r.event_type); setSourceRef(r.event_type === "product.delisted" ? "prod-1" : "11"); }}
                  className={cn(
                    "w-full rounded-xl border p-3 text-left text-xs transition",
                    eventType === r.event_type ? "border-sky-400 bg-sky-50" : "border-slate-100 bg-white hover:border-sky-200",
                  )}
                >
                  <div className="font-semibold text-slate-700">{r.label}</div>
                  <div className="mt-0.5 font-mono text-[10px] text-cyan-700">{r.event_type}</div>
                  <div className="mt-1 text-slate-500">{r.description}</div>
                </button>
              ))}
            </div>
            <label className="block text-xs text-slate-500">
              源对象引用（object:ref 的 ref 部分）
              <input
                value={sourceRef}
                onChange={(e) => setSourceRef(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-200 px-2 py-1.5 font-mono text-xs"
                placeholder={eventType === "product.delisted" ? "prod-1" : "11"}
              />
            </label>
            <button
              onClick={runPropagation}
              disabled={running || !sourceRef}
              className="flex w-full items-center justify-center gap-1.5 rounded-lg bg-sky-600 px-3 py-2 text-sm font-medium text-white hover:bg-sky-700 disabled:opacity-50"
            >
              {running ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
              执行传播
            </button>
          </div>

          <div className="lg:col-span-3">
            {rule && (
              <div className="mb-2 rounded-lg bg-slate-50 px-3 py-2 text-[11px] text-slate-500">
                传播路径：{rule.description}
              </div>
            )}
            {result ? (
              <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="space-y-2">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-emerald-700">已执行</span>
                  <span className="text-slate-500">受影响对象 <b className="text-slate-700">{result.affected_count}</b> 个</span>
                </div>
                <div className="space-y-1.5">
                  {result.affected.map((a, i) => (
                    <div key={`${a.object}-${a.ref}-${i}`}
                         className="flex items-start gap-2 rounded-lg border border-slate-100 bg-white px-3 py-2 text-xs">
                      <span className={cn("mt-0.5 shrink-0 rounded-full border px-1.5 py-0.5 text-[10px]", ACTION_STYLE[a.action] || "border-slate-200 bg-slate-50")}>
                        {a.action}{a.applied ? "·已落库" : ""}
                      </span>
                      <div>
                        <span className="font-mono text-[10px] text-cyan-700">{a.object}:{a.ref}</span>
                        <span className="ml-2 text-slate-600">{a.note}</span>
                      </div>
                    </div>
                  ))}
                </div>
                <div className="rounded-lg bg-slate-900 p-3 font-mono text-[10px] leading-5 text-slate-300">
                  <div>prev_hash: {result.prev_hash.slice(0, 32)}…</div>
                  <div>event_hash: {result.event_hash.slice(0, 32)}…</div>
                  <div className="text-slate-500">本事件已接入审计存证链，篡改将导致链条断裂</div>
                </div>
              </motion.div>
            ) : (
              <div className="flex h-40 items-center justify-center rounded-xl border border-dashed border-slate-200 text-sm text-slate-400">
                选择事件类型并执行，查看受影响对象与存证哈希
              </div>
            )}
          </div>
        </div>

        {events.length > 0 && (
          <div className="mt-4">
            <div className="mb-1.5 flex items-center gap-1.5 text-xs text-slate-500">
              <GitBranch className="h-3.5 w-3.5" /> 最近传播事件（存证链）
            </div>
            <div className="space-y-1">
              {events.slice(0, 5).map((e) => (
                <div key={e.id} className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-100 bg-white px-3 py-1.5 text-[11px]">
                  <span className="font-mono text-cyan-700">{e.event_type}</span>
                  <span className="font-mono text-slate-400">{e.source_object}</span>
                  <span className="text-slate-500">→ {e.affected_count} 个对象</span>
                  <span className="ml-auto font-mono text-slate-400">{e.event_hash?.slice(0, 16)}…</span>
                </div>
              ))}
            </div>
          </div>
        )}
      </section>

      {/* Ask-数链：LLM 经本体问答 */}
      <section className="rounded-2xl border border-sky-100 bg-white/90 p-5 shadow-sm">
        <div className="mb-3 flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-sky-600" />
          <h2 className="text-base font-semibold text-slate-800">Ask-数链</h2>
          <span className="text-xs text-slate-400">
            对标 Ask FDP：LLM 在本体查询目录上做意图选择（不生成 SQL），回答附「查了哪些对象/关系」的可解释面板
          </span>
        </div>
        <div className="mb-2 flex flex-wrap gap-1.5">
          {EXAMPLE_QUESTIONS.map((q) => (
            <button key={q} onClick={() => setQuestion(q)}
                    className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-[11px] text-slate-600 hover:border-sky-300 hover:text-sky-700">
              {q}
            </button>
          ))}
        </div>
        <div className="flex gap-2">
          <input
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") runAsk(); }}
            className="flex-1 rounded-lg border border-slate-200 px-3 py-2 text-sm"
            placeholder="用自然语言问数据，例如：三家医院的纳入标准有什么差异？"
          />
          <button
            onClick={runAsk}
            disabled={asking || !question.trim()}
            className="flex items-center gap-1.5 rounded-lg bg-sky-600 px-4 py-2 text-sm font-medium text-white hover:bg-sky-700 disabled:opacity-50"
          >
            {asking ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
            提问
          </button>
        </div>

        {askResult && (
          <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="mt-3 space-y-3">
            <div className="rounded-xl bg-sky-50 px-4 py-3 text-sm text-slate-700">
              {askResult.answer_summary}
            </div>
            {askResult.result_table.rows.length > 0 && (
              <div className="overflow-x-auto rounded-xl border border-slate-100">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-400">
                    <tr>{askResult.result_table.columns.map((c) => <th key={c} className="px-3 py-2">{c}</th>)}</tr>
                  </thead>
                  <tbody>
                    {askResult.result_table.rows.slice(0, 8).map((row, i) => (
                      <tr key={i} className="border-t border-slate-100">
                        {row.map((cell, j) => <td key={j} className="px-3 py-1.5 text-slate-600">{String(cell)}</td>)}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <div className="rounded-xl border border-cyan-100 bg-cyan-50/50 p-3">
              <div className="mb-1.5 text-[11px] font-semibold text-cyan-800">
                可解释面板 · 本体路径（{askResult.ontology_trace.mode === "llm" ? "LLM 意图选择" : askResult.ontology_trace.mode === "router" ? "判别路由（System 1）" : askResult.ontology_trace.mode === "keyword" ? "关键词命中" : askResult.ontology_trace.mode === "semantic" ? "语义召回" : "回退物理表查询"}）
              </div>
              <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                {(askResult.ontology_trace.object_labels || askResult.ontology_trace.objects).map((o, i) => (
                  <span key={o} className="rounded-full border border-cyan-200 bg-white px-2 py-0.5 text-cyan-700">{o}</span>
                ))}
              </div>
              {askResult.ontology_trace.explain && (
                <div className="mt-1.5 text-[11px] leading-5 text-slate-600">
                  路径：{askResult.ontology_trace.explain}
                </div>
              )}
              {askResult.ontology_trace.router && (
                <div className="mt-1.5 text-[11px] leading-5 text-slate-600">
                  判别路由：{askResult.ontology_trace.router.label ?? "兜底"}
                  （P={askResult.ontology_trace.router.prob?.toFixed(2)}，margin={askResult.ontology_trace.router.margin?.toFixed(2)}）
                  {Object.entries(askResult.ontology_trace.router.probs || {}).slice(0, 3).map(([k, v]) => (
                    <span key={k} className="ml-1 rounded bg-white px-1 py-0.5 text-[10px] text-cyan-700">{k} {v.toFixed(2)}</span>
                  ))}
                </div>
              )}
              {askResult.ontology_trace.params && Object.keys(askResult.ontology_trace.params).length > 0 && (
                <div className="mt-1.5 text-[11px] leading-5 text-slate-600">
                  抽取参数：{Object.entries(askResult.ontology_trace.params).map(([k, v]) => (
                    <span key={k} className="mr-1 rounded bg-white px-1 py-0.5 text-[10px] text-cyan-700">{k}={String(v)}</span>
                  ))}
                </div>
              )}
            </div>
          </motion.div>
        )}
      </section>

      {/* 智能体回写分级（治理成熟度） */}
      {writeback && (
        <section className="rounded-2xl border border-sky-100 bg-white/90 p-5 shadow-sm">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <GitBranch className="h-4 w-4 text-sky-600" />
            <h2 className="text-base font-semibold text-slate-800">智能体回写分级</h2>
            <span className="text-xs text-slate-400">
              回写三深浅：L1 告警长在决策点 → L2 采集直入正式资产 → L3 LLM 经本体问答——平台能说清每个 AI 走到哪一步
            </span>
            <span className="ml-auto flex gap-1.5 text-[11px]">
              {Object.entries(writeback.summary).map(([k, v]) => (
                <span key={k} className="rounded-full border border-slate-200 bg-white px-2 py-0.5 text-slate-600">{k} · {v} 个</span>
              ))}
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="text-slate-400">
                <tr><th className="py-1.5 pr-3">智能体</th><th className="pr-3">层级</th><th className="pr-3">证据</th><th className="pr-3">回写目标</th></tr>
              </thead>
              <tbody>
                {writeback.agents.map((a) => (
                  <tr key={a.agent} className="border-t border-sky-50">
                    <td className="py-1.5 pr-3 font-medium text-slate-700">{a.label}</td>
                    <td className="pr-3">
                      <span className={cn("rounded-full border px-1.5 py-0.5 text-[10px] font-bold",
                        a.level === "L3" ? "border-purple-200 bg-purple-50 text-purple-700"
                        : a.level === "L2" ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                        : "border-amber-200 bg-amber-50 text-amber-700")}>
                        {a.level}
                      </span>
                    </td>
                    <td className="pr-3 text-slate-600">{a.evidence}</td>
                    <td className="pr-3 font-mono text-[10px] text-cyan-700">{a.writeback}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* 标杆场景 KPI 看板 */}
      {lighthouse && (
        <section className="rounded-2xl border border-sky-100 bg-white/90 p-5 shadow-sm">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <Boxes className="h-4 w-4 text-sky-600" />
            <h2 className="text-base font-semibold text-slate-800">标杆场景 KPI 看板</h2>
            <span className="text-xs text-slate-400">三场景四段式：谁在用 / 流程怎么变 / 回写什么 / 已验证效果（数字实时计算、口径公开）</span>
          </div>
          <div className="grid gap-3 lg:grid-cols-3">
            {lighthouse.scenarios.map((s) => (
              <div key={s.key} className="rounded-xl border border-sky-100 bg-white p-4">
                <div className="text-sm font-semibold text-slate-800">{s.name}</div>
                <div className="mt-0.5 text-[11px] text-slate-400">{s.counterpart}</div>
                <div className="mt-2 space-y-1 text-[11px] leading-5 text-slate-600">
                  <div><b className="text-slate-500">谁在用：</b>{s.who_uses}</div>
                  <div><b className="text-slate-500">流程怎么变：</b>{s.process_change}</div>
                  <div><b className="text-slate-500">回写什么：</b>{s.writeback}</div>
                </div>
                <div className="mt-2 space-y-1.5">
                  {s.kpis.map((k) => (
                    <div key={k.key} className="rounded-lg bg-sky-50/60 px-2.5 py-1.5">
                      <div className="flex items-baseline gap-1">
                        <span className="text-base font-bold text-slate-800">{k.value}</span>
                        <span className="text-[10px] text-slate-400">{k.unit}</span>
                        <span className="text-[11px] text-slate-600">{k.label}</span>
                      </div>
                      <div className="text-[10px] text-slate-400">口径：{k.caliber}{k.caveat ? `（${k.caveat}）` : ""}</div>
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
          <div className="mt-2 rounded-lg bg-amber-50 px-3 py-2 text-[11px] text-amber-700">
            {lighthouse.caveat}
          </div>
        </section>
      )}

      {/* 证据透明 */}
      {evidence && (
        <section className="rounded-2xl border border-sky-100 bg-white/90 p-5 shadow-sm">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-sky-600" />
            <h2 className="text-base font-semibold text-slate-800">证据透明</h2>
            <span className="text-xs text-slate-400">
              对标 NHS「独立评估 + 阶段性透明」：每个对外数字的口径/样本/局限/来源公开（v{evidence.version}）
            </span>
          </div>
          <div className="mb-2 flex flex-wrap gap-1.5">
            {evidence.principles.map((p) => (
              <span key={p} className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[10px] text-emerald-700">{p}</span>
            ))}
          </div>
          <div className="space-y-2">
            {evidence.items.map((item) => (
              <div key={item.key} className="rounded-xl border border-slate-100 bg-white px-3 py-2">
                <div className="flex flex-wrap items-baseline gap-2">
                  <span className="text-xs font-semibold text-slate-700">{item.name}</span>
                  <span className="text-sm font-bold text-cyan-700">{item.value}{item.unit || ""}</span>
                  <span className={cn("rounded-full px-1.5 py-0.5 text-[10px]",
                    item.reproducible ? "bg-emerald-50 text-emerald-600" : "bg-amber-50 text-amber-600")}>
                    {item.reproducible ? "可复现" : "案例引用"}
                  </span>
                </div>
                <div className="mt-0.5 text-[11px] text-slate-500">口径：{item.caliber}</div>
                {item.sample && <div className="text-[10px] text-slate-400">样本：{item.sample}</div>}
                {item.limitations && <div className="text-[10px] text-amber-600">局限：{item.limitations}</div>}
                <div className="font-mono text-[10px] text-slate-400">来源：{item.source}</div>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
