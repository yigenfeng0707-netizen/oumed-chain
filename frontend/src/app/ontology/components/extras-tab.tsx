"use client";

/**
 * Tab 6 · 扩展能力（T7.10）：保留原页面能力不回归——
 * Ask-数链（LLM 经本体问答）/ 智能体回写分级 / 标杆场景 KPI 看板 / 证据透明。
 */

import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { Boxes, GitBranch, Loader2, Play, ShieldCheck, Sparkles } from "lucide-react";
import {
  askDataChain,
  getEvidenceReport,
  getLighthouse,
  getWritebackLevels,
  type EvidenceItem,
  type LighthouseScenario,
  type WritebackLevel,
} from "@/lib/api";
import { cn } from "@/lib/utils";

const EXAMPLE_QUESTIONS = [
  "三家医院的纳入标准有什么差异？",
  "心衰队列的建模人群差异",
  "数据产品成交情况怎么样",
  "患者的跨域就医轨迹",
  "数据授权覆盖情况",
];

export default function ExtrasTab() {
  const [question, setQuestion] = useState(EXAMPLE_QUESTIONS[0]);
  const [asking, setAsking] = useState(false);
  const [askResult, setAskResult] = useState<Awaited<ReturnType<typeof askDataChain>>>(null);
  const [writeback, setWriteback] = useState<{ levels: Record<string, string>; agents: WritebackLevel[]; summary: Record<string, number> } | null>(null);
  const [lighthouse, setLighthouse] = useState<{ scenarios: LighthouseScenario[]; caveat: string } | null>(null);
  const [evidence, setEvidence] = useState<{ version: string; updated_at: string; principles: string[]; items: EvidenceItem[] } | null>(null);

  useEffect(() => {
    getWritebackLevels().then((d) => d && setWriteback(d));
    getLighthouse().then((d) => d && setLighthouse(d));
    getEvidenceReport().then((d) => d && setEvidence(d));
  }, []);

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

  return (
    <div className="space-y-4">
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
                {(askResult.ontology_trace.object_labels || askResult.ontology_trace.objects).map((o) => (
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
