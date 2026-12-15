"use client";

/**
 * HPCV-GV1.0 幽门螺杆菌专病队列（燎原课题第二组 × 医疗数链平台）
 *
 * 一主五源、三层六门、双标一裁：
 * - 五源接入（省公卫/E护士/设备/社区登记/院内内镜病理，方言真实异构）
 * - 队列概况（主索引 R1-R4 合并、有效人份五条件）
 * - 感染状态 S1-S5 / 内镜分级 E1-E5 分布
 * - G0-G5 质量门禁（证书入存证链）
 * - 双标一裁（A 类/分歧标注 → 人工复核队列 → 仲裁回写）
 * - 泛癌卫士消费（胃癌风险分层，T0/T1 特征防泄漏）
 */

import { useCallback, useEffect, useState } from "react";
import { motion } from "framer-motion";
import {
  Database,
  Loader2,
  Play,
  ShieldCheck,
  Link2,
  Users,
  Microscope,
  ClipboardCheck,
  Gavel,
  Activity,
  Info,
  BadgeCheck,
} from "lucide-react";
import ReactEChartsCore from "echarts-for-react/lib/core";
import * as echarts from "echarts/core";
import { BarChart } from "echarts/charts";
import {
  GridComponent,
  TooltipComponent,
  LegendComponent,
} from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import { BrandedPageHeader } from "@/components/branded-page-header";
import {
  getHpcvSources,
  getHpcvOverview,
  runHpcvPipeline,
  getHpcvMergeLog,
  getHpcvLabels,
  arbitrateHpcvLabel,
  getHpcvRiskSummary,
  getHpcvRealCaliber,
  type HpcvOverview,
  type HpcvRealCaliber,
  type HpcvSource,
} from "@/lib/api";
import { cn } from "@/lib/utils";

echarts.use([BarChart, GridComponent, TooltipComponent, LegendComponent, CanvasRenderer]);

const STATE_COLORS: Record<string, string> = {
  S1: "#22c55e", S2: "#ef4444", S3: "#0ea5e9", S4: "#f59e0b", S5: "#94a3b8", A类人工: "#a855f7",
};

interface LabelRow {
  label_id: string;
  resident_id: string;
  label_type: string;
  label_value: string;
  label_class: string;
  disagree: boolean;
  arbitrate_result: string;
  annotator_1: string;
  annotator_2: string;
}

export default function HpcvPage() {
  const [sources, setSources] = useState<HpcvSource[]>([]);
  const [overview, setOverview] = useState<HpcvOverview | null>(null);
  const [realCaliber, setRealCaliber] = useState<HpcvRealCaliber | null>(null);
  const [merges, setMerges] = useState<{ rule: string; confidence: number; from_key: string; to_resident: string; action: string }[]>([]);
  const [labels, setLabels] = useState<LabelRow[]>([]);
  const [risk, setRisk] = useState<{ total: number; by_level: Record<string, number>; high_risk: { resident_id: string; score: number; factors: { factor: string; points: number }[] }[] } | null>(null);
  const [running, setRunning] = useState(false);
  const [arbitrating, setArbitrating] = useState<string>("");

  const refresh = useCallback(async () => {
    const [src, ov, mg, lab, riskSum, rc] = await Promise.all([
      getHpcvSources(),
      getHpcvOverview(),
      getHpcvMergeLog(),
      getHpcvLabels({ label_class: "A" }),
      getHpcvRiskSummary().catch(() => null),
      getHpcvRealCaliber().catch(() => null),
    ]);
    if (src) setSources(src.sources);
    if (ov) setOverview(ov);
    if (mg) setMerges(mg);
    if (lab) setLabels(lab as LabelRow[]);
    if (riskSum) setRisk(riskSum);
    if (rc) setRealCaliber(rc);
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  async function rerunPipeline() {
    setRunning(true);
    try {
      await runHpcvPipeline();
      await refresh();
    } finally {
      setRunning(false);
    }
  }

  async function arbitrate(labelId: string, action: "approve" | "reject", finalValue = "") {
    setArbitrating(labelId);
    try {
      await arbitrateHpcvLabel(labelId, { action, final_value: finalValue, note: finalValue ? `仲裁改写 ${finalValue}` : "仲裁维持预标" });
      await refresh();
    } finally {
      setArbitrating("");
    }
  }

  const sOption = overview && {
    grid: { left: 40, right: 16, top: 30, bottom: 28 },
    tooltip: { trigger: "axis" as const },
    xAxis: { type: "category" as const, data: Object.keys(overview.s_distribution) },
    yAxis: { type: "value" as const, name: "人数" },
    series: [{
      type: "bar" as const,
      data: Object.entries(overview.s_distribution).map(([k, v]) => ({
        value: v, itemStyle: { color: STATE_COLORS[k] || "#94a3b8", borderRadius: [6, 6, 0, 0] },
      })),
      label: { show: true, position: "top" as const, fontSize: 10 },
    }],
  };

  const eOption = overview && {
    grid: { left: 40, right: 16, top: 30, bottom: 28 },
    tooltip: { trigger: "axis" as const },
    xAxis: { type: "category" as const, data: Object.keys(overview.e_distribution) },
    yAxis: { type: "value" as const, name: "例数" },
    series: [{
      type: "bar" as const,
      data: Object.values(overview.e_distribution),
      itemStyle: { color: "#0d9488", borderRadius: [6, 6, 0, 0] },
      label: { show: true, position: "top" as const, fontSize: 10 },
    }],
  };

  return (
    <div className="mx-auto w-full max-w-6xl space-y-6 px-4 py-6">
      <BrandedPageHeader
        title="幽门螺杆菌专病队列 HPCV-GV1.0"
        description="一主五源 · 三层六门 · 双标一裁——燎原课题第二组数据集建设方案在医疗数链平台的落地：五源归集 → 主索引 → 门禁 → 标注 → 数据产品"
        badge="专病数据集"
      />

      {/* 五源接入 */}
      <section className="grid gap-3 md:grid-cols-5">
        {sources.map((s, i) => (
          <motion.div
            key={s.key}
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: i * 0.06 }}
            className="rounded-2xl border border-sky-100 bg-white/90 p-3 shadow-sm"
          >
            <div className="mb-1 flex items-center gap-1.5 text-xs font-semibold text-slate-700">
              <Database className="h-3.5 w-3.5 text-teal-600" />
              {s.label}
            </div>
            <p className="text-[11px] leading-relaxed text-slate-400">{s.dialect}</p>
            <p className="mt-1 text-[10px] text-teal-600">{s.frequency}</p>
          </motion.div>
        ))}
        {!sources.length && (
          <div className="col-span-5 rounded-2xl border border-dashed border-sky-200 bg-white/60 p-6 text-center text-sm text-slate-400">
            正在连接数据源…（请确认后端服务已启动）
          </div>
        )}
      </section>

      {/* 队列概况 */}
      <section className="rounded-2xl border border-sky-100 bg-white/90 p-5 shadow-sm">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <h2 className="flex items-center gap-2 text-base font-bold text-slate-800">
            <Users className="h-4 w-4 text-teal-600" />
            队列概况（{overview?.dataset_version ?? "GV1.0"}）
          </h2>
          <button
            onClick={rerunPipeline}
            disabled={running}
            className={cn(
              "flex items-center gap-2 rounded-xl bg-gradient-to-r from-teal-500 to-cyan-600 px-4 py-2 text-sm font-semibold text-white shadow-lg shadow-teal-500/25 transition-all",
              running && "cursor-not-allowed opacity-60"
            )}
          >
            {running ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
            {running ? "管线运行中（五源→门禁→证书）…" : "重跑全链路"}
          </button>
        </div>
        {overview ? (
          <>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-6">
              {[
                { label: "队列居民", value: overview.residents, sub: `合并前 ${overview.merge.auto_merged + overview.residents} · R2 合并 ${overview.merge.auto_merged}` },
                { label: "检测记录", value: overview.visits, sub: `有效人份率 ${((overview.valid_person_rate ?? 0) * 100).toFixed(1)}%` },
                { label: "内镜精查", value: overview.endoscopies, sub: "R-E1~E5 规则重判" },
                { label: "队列标注", value: overview.labels.total, sub: `双人 ${overview.labels.double_annotated} · 分歧 ${overview.labels.disagree}` },
                { label: "待复核结论", value: overview.triage_review.pending ?? 0, sub: "A 类/分歧/S4 自动分流" },
                { label: "门禁", value: `${overview.gate?.passed_count ?? "-"}${"/" + (overview.gate?.total_count ?? "-")}`, sub: overview.gate?.all_passed ? "证书已签发" : "未运行/未全过" },
              ].map((c) => (
                <div key={c.label} className="rounded-xl border border-sky-100 bg-sky-50/50 p-3">
                  <div className="text-xs text-slate-500">{c.label}</div>
                  <div className="text-xl font-bold text-slate-800">{c.value}</div>
                  <div className="mt-0.5 text-[10px] text-slate-400">{c.sub}</div>
                </div>
              ))}
            </div>
            {overview.gate?.all_passed && (
              <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-slate-400">
                <Link2 className="h-3.5 w-3.5" />
                <span className="font-medium text-slate-500">门禁证书（存证链）：</span>
                <span className="rounded-md bg-slate-50 px-2 py-1 font-mono text-[10px]">
                  {overview.gate.prev_hash?.slice(0, 12)}… → {overview.gate.event_hash?.slice(0, 12)}…
                </span>
                {Object.entries(overview.gate.metrics).slice(0, 5).map(([k, v]) => (
                  <span key={k} className="rounded-md bg-teal-50 px-2 py-1 text-[10px] text-teal-700">
                    {k} {v}
                  </span>
                ))}
              </div>
            )}
            <p className="mt-3 flex items-start gap-1.5 text-[11px] leading-relaxed text-slate-400">
              <Info className="mt-0.5 h-3 w-3 shrink-0" />
              {overview.caliber}。模拟数据（固定种子），与燎原课题演示逐项可对账。
            </p>
          </>
        ) : (
          <div className="rounded-xl border border-dashed border-sky-200 bg-white/60 p-6 text-center text-sm text-slate-400">
            队列未就绪——点击「重跑全链路」从五源 CSV 建库
          </div>
        )}
      </section>

      {/* 真实课题样例口径（医院真实数据，与上方模拟演示分列） */}
      {realCaliber && (
        <section className="rounded-2xl border border-amber-200 bg-amber-50/40 p-5 shadow-sm">
          <div className="mb-1 flex flex-wrap items-center gap-2">
            <BadgeCheck className="h-4 w-4 text-amber-600" />
            <h2 className="text-base font-bold text-slate-800">
              真实课题样例口径 · {realCaliber.dataset_version}
            </h2>
            <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-700">
              医院真实数据 · 已核验
            </span>
          </div>
          <p className="mb-3 text-[11px] leading-relaxed text-slate-500">
            {realCaliber.structure}；口径出自医院 2026-12-13 书面回复件，经 2026-12-15
            副本独立复跑核验零差异。行级数据不出院，本卡仅展示经核验的口径陈述，
            与上方模拟演示管线分列、勿混用。
          </p>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <div className="rounded-xl border border-amber-100 bg-white/80 p-3">
              <div className="text-xs text-slate-500">双标一致性 κ（感染状态）</div>
              <div className="text-xl font-bold text-slate-800">
                {realCaliber.double_annotation.kappa.toFixed(4)}
              </div>
              <div className="mt-0.5 text-[10px] text-slate-400">
                门槛 {realCaliber.double_annotation.threshold} · G5 通过 ·
                {" "}{realCaliber.double_annotation.n_filled}/{realCaliber.double_annotation.n_total} 填写 ·
                一致率 {realCaliber.double_annotation.agree_rate.toFixed(3)}
              </div>
            </div>
            <div className="rounded-xl border border-amber-100 bg-white/80 p-3">
              <div className="text-xs text-slate-500">质量门禁（三态）</div>
              <div className="text-xl font-bold text-slate-800">
                {realCaliber.gates.passed}+{realCaliber.gates.confirmed_limitations}+{realCaliber.gates.failed}
                <span className="text-sm font-medium text-slate-400"> / {realCaliber.gates.total}</span>
              </div>
              <div className="mt-0.5 text-[10px] text-slate-400">
                通过 {realCaliber.gates.passed} · 已确认局限 {realCaliber.gates.confirmed_limitations}（医院书面）·
                未通过 {realCaliber.gates.failed}（G4 源数据局限）
              </div>
            </div>
            <div className="rounded-xl border border-amber-100 bg-white/80 p-3">
              <div className="text-xs text-slate-500">有效人份（纳排口径）</div>
              <div className="text-xl font-bold text-slate-800">
                {realCaliber.valid_persons.count}
                <span className="text-sm font-medium text-slate-400"> / {realCaliber.valid_persons.total}</span>
              </div>
              <div className="mt-0.5 text-[10px] text-slate-400">医院书面确认 · 双口径披露</div>
            </div>
            <div className="rounded-xl border border-amber-100 bg-white/80 p-3">
              <div className="text-xs text-slate-500">字段字典版本</div>
              <div className="text-xl font-bold text-slate-800">{realCaliber.dictionary_version}</div>
              <div className="mt-0.5 text-[10px] text-slate-400">
                血清 cutoff {realCaliber.serum_cutoff.deprecated_dict}→{realCaliber.serum_cutoff.actual}{" "}
                {realCaliber.serum_cutoff.unit} · 双轨披露留痕
              </div>
            </div>
          </div>
          <div className="mt-3 flex flex-wrap gap-2 text-[10px]">
            {Object.entries(realCaliber.s_distribution).map(([k, v]) => (
              <span key={k} className="rounded-md bg-white/80 px-2 py-1 text-slate-600">
                {k} {v}
              </span>
            ))}
            <span className="rounded-md bg-white/80 px-2 py-1 text-slate-600">
              分歧仲裁 {realCaliber.double_annotation.arbitrated}/{realCaliber.double_annotation.disagree} 闭环
            </span>
            <span className="rounded-md bg-white/80 px-2 py-1 text-slate-600">
              内镜 E1–E5：{realCaliber.endoscopy.gastro_pending} 例待判（启动包就绪，待院方开放调阅后 2 周启动）
            </span>
          </div>
          <p className="mt-2 text-[10px] leading-relaxed text-slate-400">
            来源：{realCaliber.sources.join("；")}（更新于 {realCaliber.updated_at}）
          </p>
        </section>
      )}

      {/* 分布 */}
      {overview && (
        <section className="grid gap-4 lg:grid-cols-2">
          <div className="rounded-2xl border border-sky-100 bg-white/90 p-4 shadow-sm">
            <h3 className="mb-1 text-sm font-bold text-slate-800">感染状态分布（S1-S5）</h3>
            <p className="mb-2 text-[11px] text-slate-400">判定优先级：S5 无效 → S4 灰区 → S3 已根除 → S2 现症 → S1 未感染；治疗矛盾转 A 类人工</p>
            {sOption && <ReactEChartsCore echarts={echarts} option={sOption} style={{ height: 220 }} notMerge />}
          </div>
          <div className="rounded-2xl border border-sky-100 bg-white/90 p-4 shadow-sm">
            <h3 className="mb-1 text-sm font-bold text-slate-800">内镜分级分布（E1-E5）</h3>
            <p className="mb-2 text-[11px] text-slate-400">R-E5 从严（可疑/占位 → E5，人工核实方可降级）；未描述萎缩转人工</p>
            {eOption && <ReactEChartsCore echarts={echarts} option={eOption} style={{ height: 220 }} notMerge />}
          </div>
        </section>
      )}

      {/* 双标一裁：A 类标注复核队列 */}
      <section className="rounded-2xl border border-sky-100 bg-white/90 p-5 shadow-sm">
        <h2 className="mb-1 flex items-center gap-2 text-base font-bold text-slate-800">
          <Gavel className="h-4 w-4 text-violet-600" />
          双标一裁 · 人工复核队列（A 类 / 分歧）
        </h2>
        <p className="mb-3 text-xs text-slate-500">
          标注分层：A 类双标全检、B 类交叉复核、C 类预标+抽检。A 类与分歧结论经置信度分流进入复核队列——复核即仲裁，结论回写标注并存证。
        </p>
        {labels.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="text-slate-400">
                <tr className="border-b border-sky-100">
                  <th className="py-2 pr-3 font-medium">标注ID</th>
                  <th className="py-2 pr-3 font-medium">居民</th>
                  <th className="py-2 pr-3 font-medium">类型</th>
                  <th className="py-2 pr-3 font-medium">预标</th>
                  <th className="py-2 pr-3 font-medium">双标</th>
                  <th className="py-2 pr-3 font-medium">分层</th>
                  <th className="py-2 pr-3 font-medium">仲裁</th>
                  <th className="py-2 font-medium">操作</th>
                </tr>
              </thead>
              <tbody>
                {labels.slice(0, 12).map((l) => (
                  <tr key={l.label_id} className="border-b border-sky-50">
                    <td className="py-2 pr-3 font-mono text-[10px] text-slate-400">{l.label_id}</td>
                    <td className="py-2 pr-3 font-mono text-[10px]">{l.resident_id}</td>
                    <td className="py-2 pr-3">{l.label_type}</td>
                    <td className="py-2 pr-3 font-semibold">{l.label_value}</td>
                    <td className="py-2 pr-3 text-[10px] text-slate-400">
                      {l.annotator_1} / {l.annotator_2 || "—"}
                    </td>
                    <td className="py-2 pr-3">
                      <span className={cn("rounded-md px-1.5 py-0.5 text-[10px]",
                        l.label_class === "A" ? "bg-rose-50 text-rose-600" : "bg-slate-100 text-slate-500")}>
                        {l.disagree ? "分歧" : "A 类"}
                      </span>
                    </td>
                    <td className="py-2 pr-3 text-[10px] text-slate-500">
                      {l.arbitrate_result || "待仲裁"}
                    </td>
                    <td className="py-2">
                      {l.arbitrate_result ? (
                        <span className="text-[10px] text-emerald-600">已闭环</span>
                      ) : (
                        <span className="flex gap-1">
                          <button
                            onClick={() => arbitrate(l.label_id, "approve")}
                            disabled={arbitrating === l.label_id}
                            className="rounded-md bg-teal-500 px-2 py-1 text-[10px] font-medium text-white disabled:opacity-50"
                          >
                            {arbitrating === l.label_id ? "…" : "维持"}
                          </button>
                          <button
                            onClick={() => arbitrate(l.label_id, "approve", "E3")}
                            disabled={arbitrating === l.label_id}
                            className="rounded-md border border-sky-200 px-2 py-1 text-[10px] text-cyan-700 disabled:opacity-50"
                          >
                            降级E3
                          </button>
                          <button
                            onClick={() => arbitrate(l.label_id, "reject")}
                            disabled={arbitrating === l.label_id}
                            className="rounded-md border border-rose-200 px-2 py-1 text-[10px] text-rose-600 disabled:opacity-50"
                          >
                            退回
                          </button>
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {labels.length > 12 && (
              <p className="mt-2 text-[10px] text-slate-400">共 {labels.length} 条待复核，演示前 12 条（完整队列见管理后台）</p>
            )}
          </div>
        ) : (
          <p className="rounded-xl bg-slate-50 p-4 text-xs text-slate-400">复核队列为空（管线未运行或全部已仲裁）</p>
        )}
      </section>

      {/* 泛癌卫士消费 */}
      {risk && (
        <motion.section
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          className="rounded-2xl border border-sky-100 bg-white/90 p-5 shadow-sm"
        >
          <h2 className="mb-1 flex items-center gap-2 text-base font-bold text-slate-800">
            <Activity className="h-4 w-4 text-rose-500" />
            泛癌卫士 · 胃癌风险分层（消费 HPCV 队列）
          </h2>
          <p className="mb-3 text-xs text-slate-500">
            引擎 hpcv_risk_score · 数据源 hpcv_gv10——按医院标准 V1.1 风险评分框架（T0/T1 特征，
            不用内镜/病理结局预测，防标签泄漏）；高风险结论自动进医师在环
          </p>
          <div className="mb-3 grid grid-cols-3 gap-3">
            {(["低", "中", "高"] as const).map((lv) => (
              <div key={lv} className={cn("rounded-xl p-3",
                lv === "高" ? "bg-rose-50" : lv === "中" ? "bg-amber-50" : "bg-emerald-50")}>
                <div className="text-xs text-slate-500">{lv}风险</div>
                <div className="text-xl font-bold text-slate-800">{risk.by_level[lv] ?? 0}</div>
              </div>
            ))}
          </div>
          {risk.high_risk.slice(0, 5).map((h) => (
            <div key={h.resident_id} className="flex flex-wrap items-center gap-2 border-t border-sky-50 py-2 text-xs">
              <span className="font-mono text-[10px] text-slate-400">{h.resident_id}</span>
              <span className="rounded-md bg-rose-50 px-1.5 py-0.5 text-[10px] font-semibold text-rose-600">
                {h.score} 分
              </span>
              {h.factors.map((f) => (
                <span key={f.factor} className="rounded-md bg-slate-50 px-1.5 py-0.5 text-[10px] text-slate-500">
                  {f.factor} +{f.points}
                </span>
              ))}
            </div>
          ))}
        </motion.section>
      )}

      {/* 主索引合并日志 */}
      {merges.length > 0 && (
        <section className="rounded-2xl border border-sky-100 bg-white/90 p-5 shadow-sm">
          <h2 className="mb-1 flex items-center gap-2 text-base font-bold text-slate-800">
            <ClipboardCheck className="h-4 w-4 text-cyan-600" />
            主索引合并日志（R1-R4，可回滚）
          </h2>
          <p className="mb-3 text-xs text-slate-500">谁/何时/依据哪条规则合并了哪两条记录；唯一居民、全量记录——检测记录永不删除</p>
          <div className="flex flex-wrap gap-2 text-[10px]">
            {merges.slice(0, 12).map((m, i) => (
              <span key={i} className="rounded-md bg-slate-50 px-2 py-1 font-mono text-slate-500">
                {m.rule} {m.from_key} → {m.to_resident}（{m.action}）
              </span>
            ))}
            {merges.length > 12 && <span className="text-slate-400">…共 {merges.length} 条</span>}
          </div>
        </section>
      )}
    </div>
  );
}
