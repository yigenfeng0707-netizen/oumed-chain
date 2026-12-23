"use client";

/**
 * CDM 本体与变更传播（WP7 · 对标 NHS Foundry Ontology）
 *
 * NHS FDP 第一课：先统一数据模型，再谈应用繁荣。页面按 6 个分区呈现：
 * 对象与契约 / 关系与图 / 训练契约 / 术语映射 / 变更传播 / 扩展能力。
 * 各分区数据按需加载，互不阻塞；顶部概要展示本体版本/指纹/计数。
 */

import dynamic from "next/dynamic";
import { useEffect, useState } from "react";
import { Boxes, FileStack, GitBranch, Loader2, Radio, BookOpen, Waypoints } from "lucide-react";
import { BrandedPageHeader } from "@/components/branded-page-header";
import { getOntologyMeta, type OntologyMeta } from "@/lib/api";
import { cn } from "@/lib/utils";

// 分区按需加载（代码分割 + 首屏只请求当前分区数据）
const ObjectsTab = dynamic(() => import("./components/objects-tab"), { loading: () => <TabLoading /> });
const GraphTab = dynamic(() => import("./components/graph-tab"), { loading: () => <TabLoading /> });
const TrainingTab = dynamic(() => import("./components/training-tab"), { loading: () => <TabLoading /> });
const TerminologyTab = dynamic(() => import("./components/terminology-tab"), { loading: () => <TabLoading /> });
const PropagationTab = dynamic(() => import("./components/propagation-tab"), { loading: () => <TabLoading /> });
const ExtrasTab = dynamic(() => import("./components/extras-tab"), { loading: () => <TabLoading /> });

function TabLoading() {
  return (
    <div className="flex h-48 items-center justify-center rounded-2xl border border-sky-100 bg-white/90 text-sm text-slate-400">
      <Loader2 className="mr-2 h-4 w-4 animate-spin" /> 加载中…
    </div>
  );
}

const TABS = [
  { key: "objects", label: "对象与契约", icon: Boxes },
  { key: "graph", label: "关系与图", icon: Waypoints },
  { key: "training", label: "训练契约", icon: FileStack },
  { key: "terminology", label: "术语映射", icon: BookOpen },
  { key: "propagation", label: "变更传播", icon: Radio },
  { key: "extras", label: "扩展能力", icon: GitBranch },
] as const;

type TabKey = (typeof TABS)[number]["key"];

export default function OntologyPage() {
  const [tab, setTab] = useState<TabKey>("objects");
  const [meta, setMeta] = useState<OntologyMeta | null>(null);
  const [metaError, setMetaError] = useState(false);

  useEffect(() => {
    getOntologyMeta().then((d) => {
      if (d) setMeta(d);
      else setMetaError(true);
    });
  }, []);

  return (
    <div className="space-y-6">
      <BrandedPageHeader
        title="CDM 本体与变更传播"
        badge="数据底座"
        description={
          <>
            对标 NHS FDP Foundry Ontology：<b>先统一数据模型，再谈应用繁荣</b>。
            统一对象/属性契约/关系边/术语映射/训练契约全链路，变更沿边传播并入存证链。
          </>
        }
      />

      {/* 顶部概要（T7.3）：schema_version / 指纹 / 计数；加载失败提示不白屏 */}
      <section className="rounded-2xl border border-sky-100 bg-white/90 px-5 py-4 shadow-sm">
        {metaError && (
          <div className="text-xs text-amber-600">本体元信息加载失败，其余分区不受影响。</div>
        )}
        {meta ? (
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="rounded-full border border-sky-200 bg-sky-50 px-2.5 py-1 font-bold text-sky-700">
              本体 v{meta.schema_version}
            </span>
            <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-slate-600">
              指纹 <span className="font-mono">{meta.fingerprint.slice(0, 12)}…</span>
            </span>
            <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-slate-600">
              {meta.counts.objects} 对象 · {meta.counts.attributes} 属性 · {meta.counts.relations} 关系边
            </span>
            {meta.changelog.length > 0 && (
              <span className="text-[11px] text-slate-400" title={meta.changelog.map((c) => `${c.version}（${c.date}）：${c.notes}`).join("\n")}>
                变更记录 {meta.changelog.length} 条
              </span>
            )}
          </div>
        ) : (
          !metaError && (
            <div className="flex items-center gap-2 text-xs text-slate-400">
              <Loader2 className="h-3.5 w-3.5 animate-spin" /> 加载本体元信息…
            </div>
          )
        )}
      </section>

      {/* 分区导航（T7.4） */}
      <nav className="flex flex-wrap gap-1.5 rounded-2xl border border-sky-100 bg-white/90 p-2 shadow-sm">
        {TABS.map((t) => {
          const Icon = t.icon;
          return (
            <button
              key={t.key}
              onClick={() => setTab(t.key)}
              className={cn(
                "flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-sm font-medium transition",
                tab === t.key ? "bg-sky-600 text-white shadow-sm" : "text-slate-600 hover:bg-sky-50 hover:text-sky-700",
              )}
            >
              <Icon className="h-4 w-4" />
              {t.label}
            </button>
          );
        })}
      </nav>

      {/* 分区内容（按需加载，区域级错误互不影响） */}
      {tab === "objects" && <ObjectsTab />}
      {tab === "graph" && <GraphTab />}
      {tab === "training" && <TrainingTab />}
      {tab === "terminology" && <TerminologyTab />}
      {tab === "propagation" && <PropagationTab />}
      {tab === "extras" && <ExtrasTab />}
    </div>
  );
}
