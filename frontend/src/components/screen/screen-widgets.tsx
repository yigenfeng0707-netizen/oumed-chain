"use client";

import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

export const C = {
  bg: "#050D16",
  cyan: "#38BDF8",
  teal: "#2DD4BF",
  amber: "#F59E0B",
  violet: "#A78BFA",
  red: "#F87171",
  green: "#34D399",
  text: "#E2E8F0",
  muted: "#94A3B8",
  grid: "rgba(148,163,184,0.12)",
  axis: "#64748B",
};

export const KIND_COLORS: Record<string, string> = {
  patient: "#38BDF8",
  cohort_resident: "#2DD4BF",
  encounter: "#F59E0B",
  condition: "#FB923C",
  medication: "#34D399",
  observation: "#22D3EE",
  eeg_session: "#A78BFA",
  imaging_study: "#E879F9",
  cancer_assessment: "#F472B6",
  coverage: "#60A5FA",
  authorization: "#4ADE80",
  policy: "#FACC15",
  data_product: "#3B82F6",
  transaction: "#8B5CF6",
  federation_job: "#F87171",
  federated_node: "#FBBF24",
  propagation_event: "#94A3B8",
};

export function fmtNum(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return Math.round(value).toLocaleString("zh-CN");
}

export function fmtMoney(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  if (value >= 10000) return `¥${(value / 10000).toFixed(2)}万`;
  return `¥${Math.round(value).toLocaleString("zh-CN")}`;
}

export function fmtTime(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleTimeString("zh-CN", { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export function fmtDateTime(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleString("zh-CN", {
    hour12: false,
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function useCountUp(value: number | null | undefined, duration = 600): number {
  const target = typeof value === "number" && Number.isFinite(value) ? value : 0;
  const [display, setDisplay] = useState(target);
  const fromRef = useRef(target);

  useEffect(() => {
    if (typeof value !== "number" || !Number.isFinite(value)) return;
    const from = fromRef.current;
    if (from === value) return;
    if (typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      fromRef.current = value;
      setDisplay(value);
      return;
    }
    let raf = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const p = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - p, 3);
      const current = from + (value - from) * eased;
      setDisplay(current);
      if (p < 1) {
        raf = requestAnimationFrame(tick);
      } else {
        fromRef.current = value;
      }
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [value, duration]);

  return display;
}

interface KpiCardProps {
  label: string;
  value?: number | null;
  unit?: string;
  sub?: string;
  accent?: string;
  textValue?: string;
  icon?: ReactNode;
  compact?: boolean;
}

export function KpiCard({
  label,
  value,
  unit,
  sub,
  accent = C.cyan,
  textValue,
  icon,
  compact = false,
}: KpiCardProps) {
  const animated = useCountUp(value);
  const display = textValue ?? (typeof value === "number" ? Math.round(animated).toLocaleString("zh-CN") : "—");
  return (
    <div className="relative flex min-w-0 flex-1 items-center gap-3 overflow-hidden rounded-xl border border-white/5 bg-[#0B1C2A]/80 px-4 py-2.5">
      <span className="absolute inset-y-2 left-0 w-[3px] rounded-r" style={{ background: accent }} />
      {icon ? (
        <span
          className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg"
          style={{ background: `${accent}1A`, color: accent }}
        >
          {icon}
        </span>
      ) : null}
      <div className="min-w-0 flex-1">
        <div className="truncate text-[13px] text-slate-400">{label}</div>
        <div className="flex items-baseline gap-1.5">
          <span
            className={`font-mono font-bold leading-tight tracking-tight text-slate-50 ${
              compact ? "text-[26px]" : "text-[32px]"
            }`}
          >
            {display}
          </span>
          {unit ? <span className="text-[13px] text-slate-400">{unit}</span> : null}
        </div>
        {sub ? <div className="truncate text-[12px] text-slate-500">{sub}</div> : null}
      </div>
    </div>
  );
}

export function HashBadge({ hash }: { hash?: string | null }) {
  if (!hash) return <span className="text-slate-600">—</span>;
  return (
    <span className="rounded bg-white/5 px-1.5 py-0.5 font-mono text-[11px] text-slate-400">
      {hash.slice(0, 10)}
    </span>
  );
}

export function StatusPill({
  ok,
  text,
}: {
  ok: boolean;
  text: string;
}) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[12px] font-medium ${
        ok
          ? "border-[#34D399]/30 bg-[#34D399]/10 text-[#6EE7B7]"
          : "border-[#F87171]/30 bg-[#F87171]/10 text-[#FCA5A5]"
      }`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${ok ? "bg-[#34D399]" : "bg-[#F87171]"}`} />
      {text}
    </span>
  );
}

export function baseTooltip() {
  return {
    backgroundColor: "rgba(8,20,30,0.95)",
    borderColor: "rgba(79,211,255,0.35)",
    borderWidth: 1,
    padding: [8, 12],
    textStyle: { color: C.text, fontSize: 13 },
    extraCssText: "box-shadow:0 8px 24px rgba(0,0,0,.45);border-radius:8px;",
  };
}
