"use client";

/**
 * Tab 5 · 变更传播（T7.9，WP3）：规则展示传播所沿关系边与可用动作目录，
 * 执行传播（可选 payload JSON），事件列表 + 存证链连续性校验。
 */

import { useEffect, useState } from "react";
import { GitBranch, Loader2, Play, Radio, ShieldCheck } from "lucide-react";
import {
  executePropagation,
  getPropagationActions,
  getPropagationRules,
  listPropagationEvents,
  verifyPropagationEvents,
  type ChainVerifyReport,
  type PropagationAction,
  type PropagationEventDetail,
  type PropagationRule,
} from "@/lib/api";
import { cn } from "@/lib/utils";

const ACTION_STYLE: Record<string, string> = {
  update: "bg-emerald-100 text-emerald-700 border-emerald-200",
  flag_review: "bg-amber-100 text-amber-700 border-amber-200",
  notify: "bg-sky-100 text-sky-700 border-sky-200",
};

const DEFAULT_EVENT = "encounter.cancelled";

export default function PropagationTab() {
  const [rules, setRules] = useState<PropagationRule[]>([]);
  const [actions, setActions] = useState<PropagationAction[]>([]);
  const [eventType, setEventType] = useState(DEFAULT_EVENT);
  const [sourceRef, setSourceRef] = useState("11");
  const [payloadText, setPayloadText] = useState("");
  const [payloadError, setPayloadError] = useState("");
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState("");
  const [result, setResult] = useState<PropagationEventDetail | null>(null);
  const [events, setEvents] = useState<PropagationEventDetail[]>([]);
  const [verify, setVerify] = useState<ChainVerifyReport | null>(null);
  const [verifying, setVerifying] = useState(false);

  useEffect(() => {
    getPropagationRules().then((d) => d && setRules(d));
    getPropagationActions().then((d) => d && setActions(d.actions));
    listPropagationEvents().then((d) => d && setEvents(d));
  }, []);

  const actionLabel = (key: string) => actions.find((a) => a.key === key)?.label ?? key;
  const rule = rules.find((r) => r.event_type === eventType);

  async function runPropagation() {
    let payload: Record<string, unknown> = {};
    setPayloadError("");
    setRunError("");
    if (payloadText.trim()) {
      try {
        payload = JSON.parse(payloadText) as Record<string, unknown>;
      } catch {
        setPayloadError("payload 不是合法 JSON");
        return;
      }
    }
    if (eventType === "patient.transferred" && !Object.keys(payload).length) {
      payload = { to_hospital_id: 2 };
    }
    setRunning(true);
    setResult(null);
    try {
      const r = await executePropagation(eventType, sourceRef, payload);
      if (r) {
        setResult(r);
        const list = await listPropagationEvents();
        if (list) setEvents(list);
      } else {
        setRunError("执行失败：未知事件类型、源对象不存在或服务暂不可用");
      }
    } finally {
      setRunning(false);
    }
  }

  async function runVerify() {
    setVerifying(true);
    setVerify(null);
    try {
      setVerify(await verifyPropagationEvents());
    } finally {
      setVerifying(false);
    }
  }

  return (
    <div className="space-y-4">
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
                  {r.relations && r.relations.length > 0 && (
                    <div className="mt-1 flex flex-wrap gap-1">
                      {r.relations.map((rel) => (
                        <span key={rel} className="rounded border border-cyan-100 bg-cyan-50 px-1 py-0.5 font-mono text-[9px] text-cyan-700">
                          {rel}
                        </span>
                      ))}
                    </div>
                  )}
                  {r.actions && r.actions.length > 0 && (
                    <div className="mt-1 flex flex-wrap gap-1">
                      {r.actions.map((a) => (
                        <span key={a} className={cn("rounded-full border px-1.5 py-0.5 text-[9px]", ACTION_STYLE[a] || "border-slate-200 bg-slate-50 text-slate-600")}>
                          {actionLabel(a)}
                        </span>
                      ))}
                    </div>
                  )}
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
            <label className="block text-xs text-slate-500">
              payload JSON（可选，如 {"{"}&quot;to_hospital_id&quot;: 2{"}"}
              <textarea
                value={payloadText}
                onChange={(e) => setPayloadText(e.target.value)}
                rows={2}
                className="mt-1 w-full rounded-lg border border-slate-200 px-2 py-1.5 font-mono text-xs"
                placeholder='{"to_hospital_id": 2}'
              />
            </label>
            {payloadError && <div className="rounded-lg border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] text-amber-700">{payloadError}</div>}
            <button
              onClick={runPropagation}
              disabled={running || !sourceRef}
              className="flex w-full items-center justify-center gap-1.5 rounded-lg bg-sky-600 px-3 py-2 text-sm font-medium text-white hover:bg-sky-700 disabled:opacity-50"
            >
              {running ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
              执行传播
            </button>
            {runError && <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-700">{runError}</div>}
          </div>

          <div className="lg:col-span-3">
            {rule && (
              <div className="mb-2 rounded-lg bg-slate-50 px-3 py-2 text-[11px] text-slate-500">
                传播路径：{rule.description}
              </div>
            )}
            {result ? (
              <div className="space-y-2">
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
              </div>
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

      {/* 存证链连续性校验 */}
      <section className="rounded-2xl border border-sky-100 bg-white/90 p-5 shadow-sm">
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <ShieldCheck className="h-4 w-4 text-sky-600" />
          <h2 className="text-base font-semibold text-slate-800">存证链连续性校验</h2>
          <span className="text-xs text-slate-400">全量事件按 seq 排序逐个验哈希，任何篡改都会让链条断裂</span>
          <button
            onClick={runVerify}
            disabled={verifying}
            className="ml-auto flex items-center gap-1.5 rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-900 disabled:opacity-50"
          >
            {verifying ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ShieldCheck className="h-3.5 w-3.5" />}
            验证事件链
          </button>
        </div>
        {verify && (
          <div className={cn(
            "rounded-lg border px-3 py-2 text-xs",
            verify.valid ? "border-emerald-200 bg-emerald-50 text-emerald-700" : "border-rose-200 bg-rose-50 text-rose-700",
          )}>
            {verify.valid
              ? `链条连续 ✓ 共 ${verify.count} 个事件，全部哈希校验通过`
              : `链条断裂 ✗ 共 ${verify.count} 个事件，断点：${verify.broken_at ?? "未知"}`}
          </div>
        )}
      </section>
    </div>
  );
}
