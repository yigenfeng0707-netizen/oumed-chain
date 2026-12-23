"use client";

/**
 * Tab 3 · 训练契约（T7.7，WP1/WP4/WP5）：训练任务注册表 → 聚合预览 +
 * 构建清单。后端保证只返回聚合与 schema（无行级数据/标签明文）。
 */

import { useEffect, useState } from "react";
import { FileStack, Loader2, Play } from "lucide-react";
import {
  createTrainingManifest,
  getTrainingPreview,
  getTrainingTasks,
  listTrainingManifests,
  type TrainingManifest,
  type TrainingPreview,
  type TrainingTask,
} from "@/lib/api";
import { cn } from "@/lib/utils";

const TP_STYLE: Record<string, string> = {
  T0: "bg-sky-100 text-sky-700",
  T1: "bg-amber-100 text-amber-700",
  T2: "bg-rose-100 text-rose-700",
};

function StatCard({ label, value, hint, tone }: { label: string; value: string | number; hint?: string; tone?: "warn" | "ok" }) {
  return (
    <div className={cn(
      "rounded-xl border p-3",
      tone === "warn" ? "border-amber-200 bg-amber-50" : tone === "ok" ? "border-emerald-200 bg-emerald-50" : "border-slate-100 bg-white",
    )}>
      <div className="text-[10px] text-slate-400">{label}</div>
      <div className="text-lg font-bold text-slate-800">{value}</div>
      {hint && <div className="text-[10px] text-slate-400">{hint}</div>}
    </div>
  );
}

export default function TrainingTab() {
  const [tasks, setTasks] = useState<TrainingTask[]>([]);
  const [ontologyVersion, setOntologyVersion] = useState("");
  const [task, setTask] = useState<string>("");
  const [preview, setPreview] = useState<TrainingPreview | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState("");
  const [manifests, setManifests] = useState<TrainingManifest[]>([]);
  const [creating, setCreating] = useState(false);
  const [createMsg, setCreateMsg] = useState("");

  useEffect(() => {
    getTrainingTasks().then((d) => {
      if (!d) return;
      setTasks(d.tasks);
      setOntologyVersion(d.ontology_version);
      if (d.tasks.length) {
        setTask(d.tasks[0].key);
        loadPreview(d.tasks[0].key);
      }
    });
    listTrainingManifests().then((d) => d && setManifests(d.items));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function loadPreview(key: string) {
    setTask(key);
    setPreviewLoading(true);
    setPreview(null);
    setPreviewError("");
    try {
      const d = await getTrainingPreview(key);
      if (d) setPreview(d);
      else setPreviewError("预览加载失败（可能无权限或服务暂不可用）");
    } finally {
      setPreviewLoading(false);
    }
  }

  async function createManifest() {
    if (!task) return;
    setCreating(true);
    setCreateMsg("");
    try {
      const m = await createTrainingManifest(task);
      setCreateMsg(m ? `已创建清单 #${m.id}（契约哈希 ${m.feature_contract_hash.slice(0, 12)}…）` : "创建失败（可能无权限/限流）");
      const list = await listTrainingManifests(task);
      if (list) setManifests(list.items);
    } finally {
      setCreating(false);
    }
  }

  return (
    <div className="space-y-4">
      {/* 任务列表 */}
      <section className="rounded-2xl border border-sky-100 bg-white/90 p-5 shadow-sm">
        <div className="mb-3 flex items-center gap-2">
          <FileStack className="h-4 w-4 text-sky-600" />
          <h2 className="text-base font-semibold text-slate-800">训练任务注册表</h2>
          <span className="text-xs text-slate-400">
            特征集只含 T0/T1 时点特征，标签经人工认证方可入训（本体 v{ontologyVersion}）
          </span>
        </div>
        <div className="grid gap-2 md:grid-cols-3">
          {tasks.map((t) => (
            <button key={t.key}
                    onClick={() => loadPreview(t.key)}
                    className={cn(
                      "rounded-xl border p-3 text-left text-xs transition",
                      task === t.key ? "border-sky-400 bg-sky-50" : "border-slate-100 bg-white hover:border-sky-200",
                    )}>
              <div className="font-semibold text-slate-700">{t.title}</div>
              <div className="mt-0.5 font-mono text-[10px] text-cyan-700">{t.key}</div>
              <div className="mt-1 text-slate-500">
                特征时点：{t.feature_time_points.join("/")} · 标签：{t.label_types.join("/")}
              </div>
              {t.exclude_features.length > 0 && (
                <div className="mt-0.5 text-[10px] text-rose-600">排除：{t.exclude_features.join("、")}</div>
              )}
            </button>
          ))}
        </div>
      </section>

      {/* 聚合预览 */}
      <section className="rounded-2xl border border-sky-100 bg-white/90 p-5 shadow-sm">
        <div className="mb-3 flex items-center gap-2">
          <h2 className="text-base font-semibold text-slate-800">训练集聚合预览</h2>
          {previewLoading && <Loader2 className="h-4 w-4 animate-spin text-sky-600" />}
          <span className="text-xs text-slate-400">只含聚合统计与特征 schema，不返回行级数据与标签明文</span>
        </div>
        {previewError && (
          <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-700">{previewError}</div>
        )}
        {preview && (
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-2 md:grid-cols-3 lg:grid-cols-6">
              <StatCard label="ADS 行数" value={preview.n_ads_rows} />
              <StatCard label="可训练行数" value={preview.n_rows}
                        hint={preview.n_rows === 0 ? "认证标签为 0，y 为空" : undefined}
                        tone={preview.n_rows === 0 ? "warn" : "ok"} />
              <StatCard label="特征数" value={preview.n_features} />
              <StatCard label="认证标签" value={preview.n_certified_labels}
                        tone={preview.n_certified_labels === 0 ? "warn" : "ok"} />
              <StatCard label="标签状态分布"
                        value={Object.entries(preview.label_status_counts).map(([k, v]) => `${k}:${v}`).join(" ")} />
              <StatCard label="泄漏检查"
                        value={preview.leakage_check === "passed" ? "通过" : preview.leakage_check}
                        tone={preview.leakage_check === "passed" ? "ok" : "warn"} />
            </div>

            {/* 标签缺口如实披露（不隐藏） */}
            <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-700">
              标签缺口：{preview.label_gap}
            </div>

            <div className="rounded-lg bg-slate-50 px-3 py-2 font-mono text-[10px] text-slate-500">
              feature_contract_hash: {preview.feature_contract_hash}
            </div>

            {preview.excluded_t2_columns.length > 0 && (
              <div className="rounded-lg border border-rose-100 bg-rose-50 px-3 py-2 text-[11px] text-rose-700">
                T2 时点列已从特征集裁剪（防未来信息泄漏）：{preview.excluded_t2_columns.join("、")}
              </div>
            )}

            <div className="overflow-x-auto">
              <table className="w-full min-w-[680px] text-left text-xs">
                <thead className="text-slate-400">
                  <tr>
                    <th className="py-1.5 pr-3">特征</th><th className="pr-3">时点</th><th className="pr-3">角色</th>
                    <th className="pr-3">单位</th><th className="pr-3">值域</th><th className="pr-3">术语</th>
                  </tr>
                </thead>
                <tbody>
                  {preview.feature_schema.map((f) => (
                    <tr key={f.name} className="border-t border-sky-50">
                      <td className="py-1.5 pr-3 font-mono text-[11px] text-slate-700">{f.name}</td>
                      <td className="pr-3">
                        <span className={cn("rounded px-1 py-0.5 text-[10px] font-bold", TP_STYLE[f.time_point] || "bg-slate-100 text-slate-600")}>
                          {f.time_point}
                        </span>
                      </td>
                      <td className="pr-3 text-slate-500">{f.role}</td>
                      <td className="pr-3 text-slate-500">{f.unit || "—"}</td>
                      <td className="pr-3 text-slate-500">{f.value_domain || "—"}</td>
                      <td className="pr-3 font-mono text-[10px] text-cyan-700">{f.term || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>

      {/* 构建清单 */}
      <section className="rounded-2xl border border-sky-100 bg-white/90 p-5 shadow-sm">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <h2 className="text-base font-semibold text-slate-800">训练数据集构建清单</h2>
          <span className="text-xs text-slate-400">把「哪个版本本体 + 哪份特征契约 + 多少行」钉进存证（写操作限四角色）</span>
          <button
            onClick={createManifest}
            disabled={creating || !task}
            className="ml-auto flex items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-700 disabled:opacity-50"
          >
            {creating ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
            为当前任务创建清单
          </button>
        </div>
        {createMsg && <div className="mb-2 rounded-lg bg-sky-50 px-3 py-2 text-[11px] text-sky-800">{createMsg}</div>}
        {manifests.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[680px] text-left text-xs">
              <thead className="text-slate-400">
                <tr>
                  <th className="py-1.5 pr-3">#</th><th className="pr-3">任务</th><th className="pr-3">本体版本</th>
                  <th className="pr-3">契约哈希</th><th className="pr-3">行数/特征数/认证标签</th>
                  <th className="pr-3">创建人</th><th className="pr-3">时间</th>
                </tr>
              </thead>
              <tbody>
                {manifests.map((m) => (
                  <tr key={m.id} className="border-t border-sky-50">
                    <td className="py-1.5 pr-3 text-slate-400">{m.id}</td>
                    <td className="pr-3 font-mono text-[10px] text-cyan-700">{m.task}</td>
                    <td className="pr-3 text-slate-500">{m.ontology_version}</td>
                    <td className="pr-3 font-mono text-[10px] text-slate-500">{m.feature_contract_hash.slice(0, 16)}…</td>
                    <td className="pr-3 text-slate-600">{m.n_rows} / {m.n_features} / {m.n_certified_labels}</td>
                    <td className="pr-3 text-slate-500">{m.created_by}</td>
                    <td className="pr-3 text-slate-400">{m.created_at?.slice(0, 19).replace("T", " ")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="rounded-xl border border-dashed border-slate-200 px-3 py-6 text-center text-xs text-slate-400">
            暂无清单记录
          </div>
        )}
      </section>
    </div>
  );
}
