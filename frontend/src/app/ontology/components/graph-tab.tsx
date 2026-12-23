"use client";

/**
 * Tab 2 · 关系与图（T7.6）：患者跨域图谱（保留）+ HPCV 居民专病链图。
 * 居民图按 HTTP 状态分别提示：403 未授权 / 429 限流 / 404 不存在（后端固定中文文案）。
 */

import { useCallback, useState } from "react";
import { Loader2, Play, UserRoundSearch } from "lucide-react";
import {
  getOntologyPatientGraph,
  getOntologyResidentGraphWithStatus,
  type OntologyNeighbors,
  type OntologyPatientGraph,
} from "@/lib/api";
import { useUser } from "@/lib/user-context";
import OntologyGraph from "./ontology-graph";

export default function GraphTab() {
  const { userId, currentUser } = useUser();
  const [graph, setGraph] = useState<OntologyPatientGraph | null>(null);
  const [graphLoading, setGraphLoading] = useState(false);
  const [residentId, setResidentId] = useState("HPCV000001");
  const [resident, setResident] = useState<OntologyNeighbors | null>(null);
  const [residentError, setResidentError] = useState("");
  const [residentLoading, setResidentLoading] = useState(false);

  const loadGraph = useCallback(async () => {
    setGraphLoading(true);
    try {
      setGraph(await getOntologyPatientGraph(userId));
    } finally {
      setGraphLoading(false);
    }
  }, [userId]);

  async function loadResident() {
    if (!residentId.trim()) return;
    setResidentLoading(true);
    setResident(null);
    setResidentError("");
    try {
      const r = await getOntologyResidentGraphWithStatus(residentId.trim());
      if (r.status === 200 && r.data) {
        setResident(r.data);
      } else if (r.status === 403) {
        setResidentError(r.detail || "居民未授权数据使用，禁止查询");
      } else if (r.status === 429) {
        setResidentError(r.detail || "请求过于频繁，请稍后再试");
      } else if (r.status === 404) {
        setResidentError(r.detail || `居民 ${residentId} 不存在`);
      } else if (r.status === 0) {
        setResidentError("网络异常，请稍后重试");
      } else {
        setResidentError(r.detail || `查询失败（HTTP ${r.status}）`);
      }
    } finally {
      setResidentLoading(false);
    }
  }

  return (
    <div className="space-y-4">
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
            <OntologyGraph nodes={graph.nodes} edges={graph.edges} height={420} />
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

      {/* HPCV 居民专病链图 */}
      <section className="rounded-2xl border border-teal-100 bg-white/90 p-5 shadow-sm">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <UserRoundSearch className="h-4 w-4 text-teal-600" />
          <h2 className="text-base font-semibold text-slate-800">HPCV 居民专病链图</h2>
          <span className="text-xs text-slate-400">
            幽螺专病队列 7 类节点（队列居民/筛查就诊/镜检/根除治疗/随访/标签/队列）基于真实桥键相连；仅医生/监管/管理员可查
          </span>
        </div>
        <div className="flex items-center gap-2">
          <input
            value={residentId}
            onChange={(e) => setResidentId(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") loadResident(); }}
            className="w-40 rounded-lg border border-slate-200 px-3 py-2 font-mono text-xs"
            placeholder="居民 ID，如 HPCV000001"
          />
          <button
            onClick={loadResident}
            disabled={residentLoading || !residentId.trim()}
            className="flex items-center gap-1.5 rounded-lg bg-teal-600 px-3 py-2 text-xs font-medium text-white hover:bg-teal-700 disabled:opacity-50"
          >
            {residentLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
            查询专病链
          </button>
        </div>
        {residentError && (
          <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-700">
            {residentError}
          </div>
        )}
        {resident && (
          <div className="mt-3">
            <OntologyGraph nodes={resident.nodes} edges={resident.edges} height={420} />
            <div className="mt-2 flex flex-wrap gap-1.5 text-[10px] text-slate-500">
              <span className="rounded-full border border-teal-200 bg-teal-50 px-2 py-0.5 text-teal-700">
                {resident.nodes.length} 节点 · {resident.edges.length} 边
              </span>
              {Object.entries(resident.counts).map(([k, v]) => (
                <span key={k} className="rounded-full border border-slate-200 bg-white px-2 py-0.5">
                  {k} · {v}
                </span>
              ))}
            </div>
            {resident.relations_used.length > 0 && (
              <div className="mt-1 text-[11px] text-slate-400">
                使用关系边：{resident.relations_used.join(" · ")}
              </div>
            )}
            {resident.notes.map((n, i) => (
              <div key={i} className="mt-1 rounded-lg bg-teal-50 px-3 py-1.5 text-[11px] text-teal-800">{n}</div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
