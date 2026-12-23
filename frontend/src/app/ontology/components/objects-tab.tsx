"use client";

/**
 * Tab 1 · 对象与契约（T7.5）：CDM 对象目录 + 属性级训练契约/版本化列 +
 * 关系边点击触发邻接查询（supported===false 才显示"未实现"，禁用 !supported）。
 */

import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { Boxes, Loader2 } from "lucide-react";
import {
  getOntologyNeighbors,
  getOntologyObjectDetail,
  getOntologyObjects,
  type OntologyNeighbors,
  type OntologyObject,
} from "@/lib/api";
import { cn } from "@/lib/utils";
import { TYPE_COLORS } from "./ontology-graph";

// 训练时点徽章（T0 筛查前 / T1 检测时 / T2 筛查后）
const TP_STYLE: Record<string, string> = {
  T0: "bg-sky-100 text-sky-700",
  T1: "bg-amber-100 text-amber-700",
  T2: "bg-rose-100 text-rose-700",
};

const ROLE_STYLE: Record<string, string> = {
  feature: "bg-emerald-100 text-emerald-700",
  label: "bg-purple-100 text-purple-700",
};

export default function ObjectsTab() {
  const [objects, setObjects] = useState<OntologyObject[]>([]);
  const [relationCount, setRelationCount] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<Awaited<ReturnType<typeof getOntologyObjectDetail>>>(null);
  const [neighbors, setNeighbors] = useState<OntologyNeighbors | null>(null);
  const [neighborsLoading, setNeighborsLoading] = useState(false);
  const [loadError, setLoadError] = useState(false);
  const [refInput, setRefInput] = useState("11");

  useEffect(() => {
    getOntologyObjects().then((d) => {
      if (d) { setObjects(d.objects); setRelationCount(d.relation_count); }
      else setLoadError(true);
    });
  }, []);

  async function openDetail(key: string) {
    setSelected(key);
    setNeighbors(null);
    setDetail(await getOntologyObjectDetail(key));
  }

  async function queryNeighbors(objectKey: string, ref: string) {
    setNeighborsLoading(true);
    setNeighbors(null);
    try {
      setNeighbors(await getOntologyNeighbors(objectKey, ref));
    } finally {
      setNeighborsLoading(false);
    }
  }

  return (
    <div className="space-y-4">
      {loadError && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-700">
          对象目录加载失败，请稍后重试。
        </div>
      )}

      {/* 对象目录 */}
      <section className="rounded-2xl border border-sky-100 bg-white/90 p-5 shadow-sm">
        <div className="mb-3 flex items-center gap-2">
          <Boxes className="h-4 w-4 text-sky-600" />
          <h2 className="text-base font-semibold text-slate-800">CDM 对象目录</h2>
          <span className="text-xs text-slate-400">
            {objects.length} 个统一对象 · {relationCount} 条关系边 · 点击对象查看统一属性定义与权威来源
          </span>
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
              <table className="w-full min-w-[720px] text-left text-xs">
                <thead className="text-slate-400">
                  <tr>
                    <th className="py-1 pr-3">属性</th><th className="pr-3">类型</th>
                    <th className="pr-3">训练契约</th><th className="pr-3">单位 / 值域</th>
                    <th className="pr-3">术语绑定</th><th className="pr-3">版本</th>
                    <th className="pr-3">权威来源</th>
                  </tr>
                </thead>
                <tbody>
                  {detail.attributes.map((a) => (
                    <tr key={a.name} className="border-t border-sky-100/70 align-top">
                      <td className="py-1.5 pr-3 font-medium text-slate-700">
                        {a.label}<span className="ml-1 text-slate-400">{a.name}</span>
                      </td>
                      <td className="py-1.5 pr-3 text-slate-500">{a.dtype}</td>
                      <td className="py-1.5 pr-3">
                        <div className="flex flex-wrap items-center gap-1">
                          {a.time_point && (
                            <span className={cn("rounded px-1 py-0.5 text-[10px] font-bold", TP_STYLE[a.time_point] || "bg-slate-100 text-slate-600")}>
                              {a.time_point}
                            </span>
                          )}
                          {a.role && a.role !== "neither" ? (
                            <span className={cn("rounded px-1 py-0.5 text-[10px]", ROLE_STYLE[a.role] || "bg-slate-100 text-slate-600")}>
                              {a.role}
                            </span>
                          ) : <span className="text-slate-300">—</span>}
                        </div>
                      </td>
                      <td className="py-1.5 pr-3 text-slate-500">
                        {[a.unit, a.value_domain].filter(Boolean).join(" · ") || "—"}
                      </td>
                      <td className="py-1.5 pr-3 font-mono text-[10px] text-cyan-700">{a.term || "—"}</td>
                      <td className="py-1.5 pr-3 text-[10px] text-slate-500">
                        {a.since && <div>since {a.since}</div>}
                        {a.deprecated_at && (
                          <div className="text-rose-600">
                            deprecated {a.deprecated_at}{a.replaced_by ? ` → ${a.replaced_by}` : ""}
                          </div>
                        )}
                        {!a.since && !a.deprecated_at && "—"}
                      </td>
                      <td className="py-1.5 pr-3 font-mono text-[10px] text-cyan-700">{a.source}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {(detail.relations_out.length > 0 || detail.relations_in.length > 0) && (
              <div className="mt-2 space-y-1.5">
                <div className="flex flex-wrap gap-1.5">
                  {detail.relations_out.map((r) => (
                    <span key={r.key} className="rounded-full border border-orange-200 bg-white px-2 py-0.5 text-[10px] text-orange-700">
                      → {r.label} {r.cardinality}
                      {r.resolver_type === "dynamic" && <span className="ml-1 text-slate-400">动态</span>}
                    </span>
                  ))}
                  {detail.relations_in.map((r) => (
                    <span key={r.key} className="rounded-full border border-slate-200 bg-white px-2 py-0.5 text-[10px] text-slate-600">
                      ← {r.label} {r.cardinality}
                    </span>
                  ))}
                </div>
                <div className="flex items-center gap-1.5">
                  <span className="text-[11px] text-slate-500">邻接查询（实例 ref，如 encounter 11 / patient user_001）</span>
                  <input
                    value={refInput}
                    onChange={(e) => setRefInput(e.target.value)}
                    className="w-28 rounded-lg border border-slate-200 px-2 py-1 font-mono text-[11px]"
                    placeholder="11"
                  />
                  <button
                    onClick={() => queryNeighbors(detail.key, refInput)}
                    disabled={neighborsLoading || !refInput}
                    className="rounded-lg bg-cyan-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-cyan-700 disabled:opacity-50"
                  >
                    查询邻接
                  </button>
                </div>
              </div>
            )}
          </motion.div>
        )}
      </section>

      {/* 邻接查询结果 */}
      {(neighborsLoading || neighbors) && (
        <section className="rounded-2xl border border-cyan-100 bg-white/90 p-5 shadow-sm">
          <div className="mb-2 flex items-center gap-2 text-sm font-semibold text-slate-800">
            邻接查询结果
            {neighborsLoading && <Loader2 className="h-3.5 w-3.5 animate-spin text-sky-600" />}
          </div>
          {neighbors && neighbors.supported === false && (
            <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-700">
              该对象邻接查询暂未实现：{neighbors.reason}
            </div>
          )}
          {neighbors && neighbors.supported !== false && (
            <>
              {neighbors.nodes.length === 0 ? (
                <div className="space-y-1">
                  <div className="text-xs text-slate-400">该对象暂无邻接关联。</div>
                  {neighbors.notes.map((n, i) => (
                    <div key={i} className="text-[11px] text-slate-500">· {n}</div>
                  ))}
                </div>
              ) : (
                <div className="space-y-2">
                  <div className="flex flex-wrap gap-1.5 text-[10px] text-slate-500">
                    {Object.entries(neighbors.counts).map(([k, v]) => (
                      <span key={k} className="rounded-full border border-slate-200 bg-white px-2 py-0.5">{k} · {v}</span>
                    ))}
                  </div>
                  {neighbors.notes.map((n, i) => (
                    <div key={i} className="rounded-lg bg-sky-50 px-3 py-1.5 text-[11px] text-sky-800">{n}</div>
                  ))}
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="text-slate-400">
                        <tr><th className="py-1 pr-3">节点</th><th className="pr-3">对象</th><th className="pr-3">摘要</th></tr>
                      </thead>
                      <tbody>
                        {neighbors.nodes.map((n) => (
                          <tr key={n.id} className="border-t border-slate-50">
                            <td className="py-1.5 pr-3 font-medium text-slate-700">
                              <span className="mr-1.5 inline-block h-2 w-2 rounded-full align-middle"
                                    style={{ background: TYPE_COLORS[n.object] || "#64748b" }} />
                              {n.label}
                            </td>
                            <td className="py-1.5 pr-3 text-slate-500">{n.object_label}</td>
                            <td className="py-1.5 pr-3 text-slate-600">{n.summary}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {neighbors.edges.length > 0 && (
                    <div className="flex flex-wrap gap-1.5">
                      {neighbors.edges.map((e, i) => (
                        <span key={`${e.source}-${e.target}-${i}`}
                              className="rounded-full border border-slate-200 bg-white px-2 py-0.5 text-[10px] text-slate-500">
                          {e.source} —{e.relation}→ {e.target}
                        </span>
                      ))}
                    </div>
                  )}
                  {neighbors.relations_used.length > 0 && (
                    <div className="text-[11px] text-slate-400">
                      使用关系边：{neighbors.relations_used.join(" · ")}
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </section>
      )}
    </div>
  );
}
