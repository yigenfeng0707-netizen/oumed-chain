"use client";

import type { ReactNode } from "react";

interface PanelCardProps {
  title: string;
  subtitle?: string;
  right?: ReactNode;
  children: ReactNode;
  className?: string;
  bodyClassName?: string;
}

/** 深色指挥舱统一面板：细边角标 + 标题栏 + 内容区。 */
export function PanelCard({
  title,
  subtitle,
  right,
  children,
  className = "",
  bodyClassName = "",
}: PanelCardProps) {
  return (
    <section
      className={`relative flex min-h-0 flex-col overflow-hidden rounded-xl border border-[#4FD3FF]/15 bg-[#0B1C2A]/80 shadow-[inset_0_1px_0_rgba(79,211,255,0.08)] backdrop-blur-sm ${className}`}
    >
      <span className="pointer-events-none absolute left-0 top-0 h-3 w-3 border-l border-t border-[#38BDF8]/60" />
      <span className="pointer-events-none absolute bottom-0 right-0 h-3 w-3 border-b border-r border-[#38BDF8]/60" />
      <header className="flex shrink-0 items-center justify-between gap-3 border-b border-white/5 px-4 py-2.5">
        <div className="min-w-0">
          <h2 className="truncate text-[17px] font-semibold tracking-wide text-slate-100">
            {title}
          </h2>
          {subtitle ? (
            <p className="mt-0.5 truncate text-[12px] text-slate-400">{subtitle}</p>
          ) : null}
        </div>
        {right ? <div className="shrink-0">{right}</div> : null}
      </header>
      <div className={`min-h-0 flex-1 p-3 ${bodyClassName}`}>{children}</div>
    </section>
  );
}

export function EmptyHint({ text = "暂无真实数据" }: { text?: string }) {
  return (
    <div className="flex h-full min-h-[80px] items-center justify-center rounded-lg border border-dashed border-white/10 text-[13px] text-slate-500">
      {text}
    </div>
  );
}
