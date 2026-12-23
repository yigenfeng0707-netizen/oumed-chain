"use client";

/**
 * Tab 4 · 术语映射（T7.8，WP4）：术语搜索/概念详情/映射查询/种子重载。
 * 重载种子仅 operator/regulator 可见（后端同样限角色，前端只做入口显隐）。
 */

import { useEffect, useState } from "react";
import { BookOpen, Loader2, RefreshCw, Search } from "lucide-react";
import {
  getTerminologyConcept,
  getTerminologyMaps,
  reseedTerminology,
  searchTerminology,
  type TerminologyConceptDetail,
  type TerminologyMapRow,
  type TerminologySearchItem,
  type TerminologySeedStats,
} from "@/lib/api";
import { useUser } from "@/lib/user-context";
import { cn } from "@/lib/utils";

const SYSTEMS = ["LOINC", "ICD-10", "自建"];

export default function TerminologyTab() {
  const { currentUser } = useUser();
  const canSeed = currentUser.role === "operator" || currentUser.role === "regulator";

  const [q, setQ] = useState("幽门螺杆菌");
  const [system, setSystem] = useState("");
  const [items, setItems] = useState<TerminologySearchItem[]>([]);
  const [total, setTotal] = useState(0);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState("");
  const [concept, setConcept] = useState<TerminologyConceptDetail | null>(null);
  const [conceptLoading, setConceptLoading] = useState(false);
  const [maps, setMaps] = useState<TerminologyMapRow[]>([]);
  const [mapsLoading, setMapsLoading] = useState(false);
  const [seedStats, setSeedStats] = useState<TerminologySeedStats | null>(null);
  const [seeding, setSeeding] = useState(false);
  const [seedError, setSeedError] = useState("");

  async function runSearch(query = q, sys = system) {
    if (!query.trim()) return;
    setSearching(true);
    setSearchError("");
    setConcept(null);
    try {
      const d = await searchTerminology(query.trim(), sys || undefined);
      if (d) { setItems(d.items); setTotal(d.total); }
      else setSearchError("搜索失败，请稍后重试");
    } finally {
      setSearching(false);
    }
  }

  useEffect(() => { void runSearch("幽门螺杆菌", ""); loadMaps(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function openConcept(id: number) {
    setConceptLoading(true);
    setConcept(null);
    try {
      setConcept(await getTerminologyConcept(id));
    } finally {
      setConceptLoading(false);
    }
  }

  async function loadMaps() {
    setMapsLoading(true);
    try {
      const d = await getTerminologyMaps();
      if (d) setMaps(d.items);
    } finally {
      setMapsLoading(false);
    }
  }

  async function reseed() {
    setSeeding(true);
    setSeedStats(null);
    setSeedError("");
    try {
      const d = await reseedTerminology();
      if (d) setSeedStats(d);
      else setSeedError("重载失败（可能无权限或限流）");
      void runSearch();
    } finally {
      setSeeding(false);
    }
  }

  return (
    <div className="space-y-4">
      {/* 搜索 */}
      <section className="rounded-2xl border border-sky-100 bg-white/90 p-5 shadow-sm">
        <div className="mb-3 flex items-center gap-2">
          <BookOpen className="h-4 w-4 text-sky-600" />
          <h2 className="text-base font-semibold text-slate-800">术语搜索</h2>
          <span className="text-xs text-slate-400">规范名 / 编码 / 同义词子串，大小写不敏感；跨体系映射可追溯</span>
          {canSeed && (
            <button
              onClick={reseed}
              disabled={seeding}
              className="ml-auto flex items-center gap-1.5 rounded-lg border border-sky-200 bg-white px-3 py-1.5 text-xs font-medium text-sky-700 hover:bg-sky-50 disabled:opacity-50"
            >
              {seeding ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
              重载术语种子
            </button>
          )}
        </div>
        {seedError && <div className="mb-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-700">{seedError}</div>}
        {seedStats && (
          <div className="mb-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-700">
            种子重载完成：概念新建 {seedStats.created} / 跳过 {seedStats.skipped}；同义词 {seedStats.synonyms_created}/{seedStats.synonyms_skipped}；
            关系 {seedStats.relationships_created}/{seedStats.relationships_skipped}；映射 {seedStats.maps_created}/{seedStats.maps_skipped}
          </div>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative flex-1 min-w-[220px]">
            <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-slate-300" />
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") runSearch(); }}
              className="w-full rounded-lg border border-slate-200 py-2 pl-8 pr-3 text-sm"
              placeholder="搜索术语，如：幽门螺杆菌 / HP 阳性"
            />
          </div>
          <div className="flex gap-1">
            {["", ...SYSTEMS].map((s) => (
              <button key={s || "all"}
                      onClick={() => { setSystem(s); runSearch(q, s); }}
                      className={cn(
                        "rounded-full border px-2.5 py-1 text-[11px]",
                        system === s ? "border-sky-400 bg-sky-50 text-sky-700" : "border-slate-200 bg-white text-slate-500",
                      )}>
                {s || "全部体系"}
              </button>
            ))}
          </div>
          <button
            onClick={() => runSearch()}
            disabled={searching || !q.trim()}
            className="flex items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-2 text-xs font-medium text-white hover:bg-sky-700 disabled:opacity-50"
          >
            {searching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Search className="h-3.5 w-3.5" />}
            搜索
          </button>
        </div>
        {searchError && <div className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-700">{searchError}</div>}
        {items.length > 0 && (
          <div className="mt-3">
            <div className="mb-1.5 text-[11px] text-slate-400">共 {total} 条，点击行查看概念详情</div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="text-slate-400">
                  <tr><th className="py-1 pr-3">体系</th><th className="pr-3">编码</th><th className="pr-3">规范名</th><th className="pr-3">同义词</th></tr>
                </thead>
                <tbody>
                  {items.map((it) => (
                    <tr key={it.id}
                        onClick={() => openConcept(it.id)}
                        className="cursor-pointer border-t border-sky-50 hover:bg-sky-50/60">
                      <td className="py-1.5 pr-3">
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600">{it.system}</span>
                      </td>
                      <td className="pr-3 font-mono text-[10px] text-cyan-700">{it.code}</td>
                      <td className="pr-3 font-medium text-slate-700">{it.display}</td>
                      <td className="pr-3 text-slate-500">{it.synonyms.join(" · ") || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
        {conceptLoading && <div className="mt-3 flex items-center gap-2 text-xs text-slate-400"><Loader2 className="h-3.5 w-3.5 animate-spin" /> 加载概念详情…</div>}
      </section>

      {/* 概念详情 */}
      {concept && (
        <section className="rounded-2xl border border-cyan-100 bg-white/90 p-5 shadow-sm">
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <span className="text-sm font-semibold text-slate-800">{concept.display}</span>
            <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600">{concept.system}</span>
            <span className="font-mono text-xs text-cyan-700">{concept.code}</span>
            {concept.obsolete_time && (
              <span className="rounded bg-rose-50 px-1.5 py-0.5 text-[10px] text-rose-600">已废弃 {concept.obsolete_time.slice(0, 10)}</span>
            )}
          </div>
          {concept.definition && <div className="mb-2 text-xs text-slate-600">{concept.definition}</div>}
          {concept.synonyms.length > 0 && (
            <div className="mb-2 flex flex-wrap gap-1.5">
              {concept.synonyms.map((s, i) => (
                <span key={i} className="rounded-full border border-slate-200 bg-white px-2 py-0.5 text-[10px] text-slate-600">
                  {s.synonym}（{s.lang}{s.type ? `·${s.type}` : ""}）
                </span>
              ))}
            </div>
          )}
          <div className="grid gap-3 md:grid-cols-2">
            <div>
              <div className="mb-1 text-[11px] font-semibold text-slate-500">出边关系（IS-A 等）</div>
              {concept.relationships_out.length === 0 ? <div className="text-[11px] text-slate-400">—</div> : concept.relationships_out.map((r, i) => (
                <div key={i} className="text-[11px] text-slate-600">
                  —{r.relationship_id}→ <span className="font-medium">{r.target.display}</span>
                  <span className="ml-1 font-mono text-slate-400">{r.target.system}:{r.target.code}</span>
                </div>
              ))}
              <div className="mb-1 mt-2 text-[11px] font-semibold text-slate-500">出边映射（跨体系）</div>
              {concept.maps_out.length === 0 ? <div className="text-[11px] text-slate-400">—</div> : concept.maps_out.map((m, i) => (
                <div key={i} className="text-[11px] text-slate-600">
                  [{m.map_type}] → <span className="font-medium">{m.target.display}</span>
                  <span className="ml-1 font-mono text-slate-400">{m.target.system}:{m.target.code}</span>
                </div>
              ))}
            </div>
            <div>
              <div className="mb-1 text-[11px] font-semibold text-slate-500">入边关系</div>
              {concept.relationships_in.length === 0 ? <div className="text-[11px] text-slate-400">—</div> : concept.relationships_in.map((r, i) => (
                <div key={i} className="text-[11px] text-slate-600">
                  <span className="font-medium">{r.source.display}</span> —{r.relationship_id}→ 本概念
                  <span className="ml-1 font-mono text-slate-400">{r.source.system}:{r.source.code}</span>
                </div>
              ))}
              <div className="mb-1 mt-2 text-[11px] font-semibold text-slate-500">入边映射</div>
              {concept.maps_in.length === 0 ? <div className="text-[11px] text-slate-400">—</div> : concept.maps_in.map((m, i) => (
                <div key={i} className="text-[11px] text-slate-600">
                  [{m.map_type}] <span className="font-medium">{m.source.display}</span>
                  <span className="ml-1 font-mono text-slate-400">{m.source.system}:{m.source.code}</span> → 本概念
                </div>
              ))}
            </div>
          </div>
        </section>
      )}

      {/* 映射总表 */}
      <section className="rounded-2xl border border-sky-100 bg-white/90 p-5 shadow-sm">
        <div className="mb-2 flex items-center gap-2">
          <h2 className="text-base font-semibold text-slate-800">跨体系映射总表</h2>
          <span className="text-xs text-slate-400">同一临床概念在 LOINC / ICD-10 / 自建体系间的等价与映射关系</span>
          <button onClick={loadMaps} disabled={mapsLoading}
                  className="ml-auto flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-50 disabled:opacity-50">
            {mapsLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
            刷新
          </button>
        </div>
        {maps.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-200 px-3 py-6 text-center text-xs text-slate-400">暂无映射记录</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="text-slate-400">
                <tr><th className="py-1 pr-3">映射类型</th><th className="pr-3">源概念</th><th className="pr-3">目标概念</th></tr>
              </thead>
              <tbody>
                {maps.map((m, i) => (
                  <tr key={i} className="border-t border-sky-50">
                    <td className="py-1.5 pr-3">
                      <span className={cn("rounded px-1.5 py-0.5 text-[10px]",
                        m.map_type === "equivalent" ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-600")}>
                        {m.map_type}
                      </span>
                    </td>
                    <td className="pr-3 text-slate-600">
                      {m.source.display}
                      <span className="ml-1 font-mono text-[10px] text-slate-400">{m.source.system}:{m.source.code}</span>
                    </td>
                    <td className="pr-3 text-slate-600">
                      {m.target.display}
                      <span className="ml-1 font-mono text-[10px] text-slate-400">{m.target.system}:{m.target.code}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
