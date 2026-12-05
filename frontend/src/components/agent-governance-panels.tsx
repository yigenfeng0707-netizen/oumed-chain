"use client";

/**
 * Agent 分层决策治理面板（P1 置信度分流 / P2 可演化治理规则）
 *
 * 挂在委托方治理台下，与审批/审计/报表同屏：
 * - 复核队列：低置信结论（数据缺失、人群基线等）待医师或监管复核，通过/驳回均入存证链；
 * - 规则演化：质保门分线、4 级域清单、矛盾检测属性、分流阈值——提案前先看金标回放，
 *   回放劣化的提案会被拒并留痕；上线即热生效。
 * 请求函数由宿主页面注入（管理后台用 X-Admin-Token）。
 */

import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ClipboardCheck,
  Loader2,
  RefreshCw,
  SlidersHorizontal,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import type {
  GovernanceCall,
  GovernanceRuleItem,
  RuleCatalog,
  RuleCatalogItem,
  RuleReplayReport,
  RuleStatus,
  TriageItem,
  TriageQueueResponse,
  TriageStats,
} from "@/lib/api";

// 清单型参数：输入框用逗号分隔，提交前拆成数组
const _LIST_PARAMS = new Set(["objects", "attributes"]);

function fmtTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString("zh-CN", {
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

/** 参数的人读展示：清单显示项数，数值原样 */
function fmtParams(p: Record<string, unknown>): string {
  return Object.entries(p)
    .map(([k, v]) => (Array.isArray(v) ? `${k}（${v.length} 项）` : `${k}=${String(v)}`))
    .join(" · ");
}

/** 取出后端错误文案：业务错误 {detail:{code,detail}} / {detail:"..."}，校验错误为列表 */
function errText(body: unknown, fallback: string): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (detail && typeof detail === "object" && "detail" in detail) {
      return String((detail as { detail: unknown }).detail);
    }
  }
  return fallback;
}

const STATUS_LABEL: Record<RuleStatus, { text: string; className: string }> = {
  proposed: { text: "待上线", className: "bg-sky-100 text-sky-700" },
  active: { text: "生效中", className: "bg-cyan-100 text-cyan-700" },
  retired: { text: "已淘汰", className: "bg-slate-100 text-slate-500" },
  rejected: { text: "回放被拒", className: "bg-red-100 text-red-600" },
};

// ---------------------------------------------------------------------------
// 复核队列
// ---------------------------------------------------------------------------

export function TriageQueuePanel({ call }: { call: GovernanceCall }) {
  const [items, setItems] = useState<TriageItem[]>([]);
  const [stats, setStats] = useState<TriageStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    const [queue, st] = await Promise.all([
      call("/api/governance/triage?status=pending&limit=20"),
      call("/api/governance/triage/stats"),
    ]);
    if (queue.ok) setItems((queue.body as TriageQueueResponse).items);
    else setError(errText(queue.body, "复核队列加载失败"));
    if (st.ok) setStats(st.body as TriageStats);
    setLoading(false);
  }, [call]);

  useEffect(() => {
    void load();
  }, [load]);

  async function review(item: TriageItem, action: "approve" | "reject") {
    setBusyId(item.id);
    setError("");
    const res = await call(`/api/governance/triage/${encodeURIComponent(item.id)}/review`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, note: notes[item.id] || "" }),
    });
    setBusyId(null);
    if (!res.ok) setError(errText(res.body, "复核失败"));
    await load();
  }

  const reviewed = stats
    ? (stats.by_status.approved || 0) + (stats.by_status.rejected || 0)
    : 0;

  return (
    <Card className="rounded-xl border border-gray-100 bg-white shadow-sm">
      <CardHeader className="pb-2">
        <CardTitle className="flex flex-wrap items-center gap-2 text-base font-semibold">
          <ClipboardCheck className="h-4 w-4 text-amber-600" />
          低置信结论复核队列
          <span className="text-xs font-normal text-muted-foreground">
            智能体结论按置信度分流：低于阈值的进入本队列，复核结论入存证链
          </span>
          <Button size="sm" variant="ghost" className="ml-auto h-7 px-2" onClick={() => void load()}>
            <RefreshCw className="mr-1 h-3 w-3" /> 刷新
          </Button>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        {stats && (
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <div className="rounded-lg bg-amber-50 p-3 text-center">
              <div className="text-xl font-bold text-amber-700">{stats.by_status.pending || 0}</div>
              <div className="text-[11px] text-muted-foreground">待复核</div>
            </div>
            <div className="rounded-lg bg-slate-50 p-3 text-center">
              <div className="text-xl font-bold text-slate-800">{stats.by_status.auto || 0}</div>
              <div className="text-[11px] text-muted-foreground">自动通过（留痕）</div>
            </div>
            <div className="rounded-lg bg-slate-50 p-3 text-center">
              <div className="text-xl font-bold text-slate-800">{reviewed}</div>
              <div className="text-[11px] text-muted-foreground">已复核</div>
            </div>
            <div className="rounded-lg bg-slate-50 p-3 text-center">
              <div className="text-xl font-bold text-slate-800">{(stats.threshold * 100).toFixed(0)}%</div>
              <div className="text-[11px] text-muted-foreground">当前分流阈值</div>
            </div>
          </div>
        )}
        {error && (
          <p className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-600">{error}</p>
        )}
        {loading ? (
          <div className="flex h-16 items-center justify-center text-xs text-muted-foreground">
            <Loader2 className="mr-2 h-4 w-4 animate-spin" /> 加载复核队列…
          </div>
        ) : items.length === 0 ? (
          <p className="text-xs text-muted-foreground">
            暂无待复核结论——用户触发健康预警或泛癌评估后，低置信结论会出现在这里
          </p>
        ) : (
          items.map((t) => (
            <div key={t.id} className="rounded-lg border border-amber-100 bg-amber-50/40 p-3">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Badge className="bg-amber-100 text-[10px] text-amber-700">{t.basis_label}</Badge>
                    <Badge variant="outline" className="text-[10px]">
                      {t.source === "cancer" ? "泛癌卫士" : "健康卫士"}
                    </Badge>
                    <span className="text-[11px] text-muted-foreground">
                      {t.subject_ref || "人群级结论（不归属具体患者）"}
                    </span>
                  </div>
                  <p className="mt-1 text-xs font-medium text-slate-800">{t.conclusion}</p>
                  <p className="text-[11px] text-muted-foreground">
                    {t.reason} · 出现 {t.occurrences} 次 · {fmtTime(t.last_seen_at)}
                  </p>
                </div>
                <div className="text-right">
                  <div className="text-lg font-bold text-amber-700">
                    {(t.confidence * 100).toFixed(0)}%
                  </div>
                  <div className="text-[10px] text-muted-foreground">
                    阈值 {(t.threshold * 100).toFixed(0)}%
                  </div>
                </div>
              </div>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <Input
                  value={notes[t.id] || ""}
                  onChange={(e) => setNotes((n) => ({ ...n, [t.id]: e.target.value }))}
                  placeholder="复核意见（可选，入存证链）"
                  className="h-8 max-w-xs text-xs"
                />
                <Button
                  size="sm"
                  className="h-8"
                  disabled={busyId === t.id}
                  onClick={() => void review(t, "approve")}
                >
                  通过
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  className="h-8"
                  disabled={busyId === t.id}
                  onClick={() => void review(t, "reject")}
                >
                  驳回
                </Button>
              </div>
            </div>
          ))
        )}
        <p className="text-[10px] text-muted-foreground">
          复核是终态：被驳回的结论再次出现不会重新入队；阈值上调后，已自动通过的低置信结论会回到本队列
        </p>
      </CardContent>
    </Card>
  );
}

// ---------------------------------------------------------------------------
// 可演化治理规则
// ---------------------------------------------------------------------------

export function RuleEvolutionPanel({ call }: { call: GovernanceCall }) {
  const [catalog, setCatalog] = useState<RuleCatalog | null>(null);
  const [history, setHistory] = useState<GovernanceRuleItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [editing, setEditing] = useState<string | null>(null); // 正在调整的规则键
  const [draft, setDraft] = useState<Record<string, string>>({}); // 各参数的输入框原文
  const [reason, setReason] = useState("");
  const [report, setReport] = useState<RuleReplayReport | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    const [cat, hist] = await Promise.all([
      call("/api/governance/rules"),
      call("/api/governance/rules/history"),
    ]);
    if (cat.ok) setCatalog(cat.body as RuleCatalog);
    if (hist.ok) setHistory((hist.body as { items: GovernanceRuleItem[] }).items);
    if (!cat.ok) setError(errText(cat.body, "规则目录加载失败"));
    setLoading(false);
  }, [call]);

  useEffect(() => {
    void load();
  }, [load]);

  function startEdit(rule: RuleCatalogItem) {
    setEditing(rule.key);
    setDraft(
      Object.fromEntries(
        Object.entries(rule.effective).map(([k, v]) => [
          k,
          Array.isArray(v) ? v.join(", ") : String(v),
        ]),
      ),
    );
    setReason("");
    setReport(null);
    setError("");
    setNotice("");
  }

  /** 输入框原文 → 提交参数：清单型拆数组，其余尝试数值（空串原样提交，由后端校验拒绝） */
  function draftParams(): Record<string, unknown> {
    const out: Record<string, unknown> = {};
    for (const [k, raw] of Object.entries(draft)) {
      if (_LIST_PARAMS.has(k)) {
        out[k] = raw
          .split(/[，,]/)
          .map((s) => s.trim())
          .filter(Boolean);
      } else {
        const n = Number(raw);
        out[k] = raw.trim() === "" ? raw : n;
      }
    }
    return out;
  }

  async function preview() {
    if (!editing) return;
    setBusy("preview");
    setError("");
    const res = await call("/api/governance/rules/replay", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rule_key: editing, params: draftParams() }),
    });
    setBusy(null);
    if (res.ok) setReport(res.body as RuleReplayReport);
    else setError(errText(res.body, "回放预览失败"));
  }

  async function propose() {
    if (!editing) return;
    setBusy("propose");
    setError("");
    setNotice("");
    const res = await call("/api/governance/rules/propose", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rule_key: editing, params: draftParams(), note: reason }),
    });
    setBusy(null);
    if (!res.ok) {
      setError(errText(res.body, "提案失败"));
      return;
    }
    const row = res.body as GovernanceRuleItem;
    setNotice(
      row.status === "rejected"
        ? "回放劣化：该提案已被拒绝，并作为规则历史留痕（不可上线）"
        : `已提案（v${row.version}），待监管上线`,
    );
    setEditing(null);
    setReport(null);
    await load();
  }

  async function transition(row: GovernanceRuleItem, action: "activate" | "retire") {
    setBusy(`${action}:${row.id}`);
    setError("");
    setNotice("");
    const res = await call(`/api/governance/rules/${encodeURIComponent(row.id)}/${action}`, {
      method: "POST",
    });
    setBusy(null);
    if (!res.ok) {
      setError(errText(res.body, action === "activate" ? "上线失败" : "淘汰失败"));
      return;
    }
    setNotice(action === "activate" ? `规则 v${row.version} 已上线，即时生效` : `规则 v${row.version} 已淘汰，回落代码默认值`);
    await load();
  }

  const golden = report?.golden;
  const historyNumbers = report
    ? Object.entries(report.history).filter(([, v]) => typeof v === "number")
    : [];

  return (
    <Card className="rounded-xl border border-gray-100 bg-white shadow-sm">
      <CardHeader className="pb-2">
        <CardTitle className="flex flex-wrap items-center gap-2 text-base font-semibold">
          <SlidersHorizontal className="h-4 w-4 text-cyan-600" />
          可演化治理规则
          <span className="text-xs font-normal text-muted-foreground">
            提案 → 金标集回放 → 上线 / 淘汰；回放劣化即拒并留痕
          </span>
          <Button size="sm" variant="ghost" className="ml-auto h-7 px-2" onClick={() => void load()}>
            <RefreshCw className="mr-1 h-3 w-3" /> 刷新
          </Button>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        {error && (
          <p className="flex items-center gap-1.5 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-600">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0" /> {error}
          </p>
        )}
        {notice && (
          <p className="flex items-center gap-1.5 rounded-lg bg-green-50 px-3 py-2 text-xs text-green-700">
            <CheckCircle2 className="h-3.5 w-3.5 shrink-0" /> {notice}
          </p>
        )}
        {loading && !catalog ? (
          <div className="flex h-16 items-center justify-center text-xs text-muted-foreground">
            <Loader2 className="mr-2 h-4 w-4 animate-spin" /> 加载规则目录…
          </div>
        ) : (
          catalog?.rules.map((rule) => (
            <div key={rule.key} className="rounded-lg border border-gray-100 p-3">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <span className="text-sm font-semibold text-slate-800">{rule.label}</span>
                  <code className="ml-2 text-[10px] text-muted-foreground">{rule.key}</code>
                  <p className="mt-0.5 text-[11px] text-muted-foreground">{rule.description}</p>
                </div>
                <div className="flex items-center gap-2">
                  <Badge
                    className={`text-[10px] ${
                      rule.source === "rule" ? "bg-cyan-100 text-cyan-700" : "bg-slate-100 text-slate-600"
                    }`}
                  >
                    {rule.source === "rule" ? `规则 v${rule.version} 生效中` : "代码默认值"}
                  </Badge>
                  <Button size="sm" variant="outline" className="h-8" onClick={() => startEdit(rule)}>
                    调整
                  </Button>
                </div>
              </div>
              <p className="mt-2 text-[11px] text-slate-600">
                当前生效：<span className="font-mono">{fmtParams(rule.effective)}</span>
              </p>

              {editing === rule.key && (
                <div className="mt-3 space-y-2 rounded-lg bg-slate-50 p-3">
                  <div className="grid gap-2 md:grid-cols-2">
                    {Object.entries(draft).map(([k, v]) => (
                      <label key={k} className="block text-[11px] text-muted-foreground">
                        {k}
                        <Input
                          value={v}
                          onChange={(e) => {
                            setDraft((d) => ({ ...d, [k]: e.target.value }));
                            setReport(null); // 参数变了，旧回放报告作废
                          }}
                          className="mt-1 h-8 font-mono text-xs"
                        />
                      </label>
                    ))}
                  </div>
                  <Input
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                    placeholder="变更理由（必填，入规则历史）"
                    className="h-8 text-xs"
                  />
                  <div className="flex flex-wrap items-center gap-2">
                    <Button size="sm" variant="outline" className="h-8" disabled={busy !== null} onClick={() => void preview()}>
                      回放预览
                    </Button>
                    <Button
                      size="sm"
                      className="h-8"
                      disabled={busy !== null || !reason.trim()}
                      onClick={() => void propose()}
                    >
                      提交提案
                    </Button>
                    <Button size="sm" variant="ghost" className="h-8" onClick={() => setEditing(null)}>
                      取消
                    </Button>
                  </div>

                  {report && (
                    <div
                      className={`rounded-lg border p-3 text-xs ${
                        report.degraded ? "border-red-100 bg-red-50" : "border-green-100 bg-green-50"
                      }`}
                    >
                      <p className={`flex items-center gap-1.5 font-semibold ${report.degraded ? "text-red-600" : "text-green-700"}`}>
                        {report.degraded ? (
                          <><AlertTriangle className="h-3.5 w-3.5" /> 回放劣化：不可上线</>
                        ) : (
                          <><CheckCircle2 className="h-3.5 w-3.5" /> 回放通过：可提交提案</>
                        )}
                      </p>
                      {golden?.error ? (
                        <p className="mt-1 text-red-600">
                          金标集不可用，无法证明不劣化——按 fail-closed 拒绝上线
                        </p>
                      ) : golden?.baseline && golden.proposed ? (
                        <>
                          <p className="mt-1 text-slate-600">
                            金标准确率 {(golden.baseline.accuracy * 100).toFixed(1)}% →{" "}
                            {(golden.proposed.accuracy * 100).toFixed(1)}%（{golden.proposed.cases} 例）；误放行{" "}
                            {golden.baseline.false_accept} → {golden.proposed.false_accept}
                          </p>
                          {golden.proposed.false_accept_cases.length > 0 && (
                            <p className="mt-1 text-red-600">
                              不该放行却放行：{golden.proposed.false_accept_cases.join("、")}
                            </p>
                          )}
                          {golden.proposed.missed_cases.length > 0 && (
                            <p className="mt-1 text-amber-700">
                              该通过却拦下：{golden.proposed.missed_cases.join("、")}
                            </p>
                          )}
                        </>
                      ) : null}
                      {historyNumbers.length > 0 && (
                        <p className="mt-1 text-muted-foreground">
                          存量影响预览：
                          {historyNumbers.map(([k, v]) => `${k}=${String(v)}`).join(" · ")}
                        </p>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          ))
        )}

        {history.length > 0 && (
          <div className="space-y-1.5">
            <p className="text-xs font-semibold text-slate-700">规则历史（谁 / 何时 / 为什么改）</p>
            {history.map((h) => (
              <div
                key={h.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-gray-50 px-3 py-2 text-[11px]"
              >
                <div className="min-w-0">
                  <Badge className={`mr-1.5 text-[10px] ${STATUS_LABEL[h.status].className}`}>
                    {STATUS_LABEL[h.status].text}
                  </Badge>
                  <span className="font-medium text-slate-700">
                    {h.label} v{h.version}
                  </span>
                  <span className="ml-2 font-mono text-slate-500">{fmtParams(h.params)}</span>
                  <p className="mt-0.5 text-muted-foreground">
                    {h.note} · {h.proposed_by} · {fmtTime(h.created_at)}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  {h.status === "proposed" && (
                    <Button
                      size="sm"
                      className="h-7"
                      disabled={busy !== null}
                      onClick={() => void transition(h, "activate")}
                    >
                      上线
                    </Button>
                  )}
                  {h.status === "active" && (
                    <Button
                      size="sm"
                      variant="outline"
                      className="h-7"
                      disabled={busy !== null}
                      onClick={() => void transition(h, "retire")}
                    >
                      淘汰
                    </Button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
        <p className="text-[10px] text-muted-foreground">
          上线仅监管角色可操作；上线前会重跑金标回放（复验），并把受影响的存量对象（如回到队列的结论、需复核的应用）记入传播事件链
        </p>
      </CardContent>
    </Card>
  );
}

export function AgentGovernancePanels({ call }: { call: GovernanceCall }) {
  return (
    <div className="space-y-4">
      <TriageQueuePanel call={call} />
      <RuleEvolutionPanel call={call} />
    </div>
  );
}
