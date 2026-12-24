"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  Activity,
  ArrowLeft,
  ChevronRight,
  Clock,
  Info,
  LayoutGrid,
  Maximize2,
  Minimize2,
  Monitor,
  Pause,
  Play,
  Radio,
  RefreshCw,
  X,
} from "lucide-react";
import {
  fetchScreenJson,
  useScreenPolling,
  type ScreenObjectDetail,
  type ScreenOverview,
} from "@/lib/screen-api";
import {
  SceneHpcv,
  SceneMarket,
  SceneOntology,
  SceneOverview,
} from "./screen-scenes";
import { C, HashBadge, fmtDateTime, fmtTime } from "./screen-widgets";

const SCENES = [
  { id: "overview", label: "全域可信流通舱" },
  { id: "ontology", label: "本体与变更传播" },
  { id: "hpcv", label: "联邦网络与 HPCV 专病链" },
  { id: "market", label: "交易质保与存证链" },
];

const ROTATE_MS = 30000;
const POLL_MS = 15000;

interface DrawerState {
  key: string;
  label: string;
}

function TickerItem({ item }: { item: ScreenOverview["feed"][number] }) {
  const kindLabel: Record<string, string> = {
    ontology: "本体",
    federation: "联邦",
    market: "流通",
    exchange: "质保",
    hpcv: "专病",
    anchor: "锚定",
  };
  const color: Record<string, string> = {
    ontology: C.cyan,
    federation: C.violet,
    market: C.teal,
    exchange: C.green,
    hpcv: C.amber,
    anchor: C.amber,
  };
  return (
    <span className="inline-flex shrink-0 items-center gap-2 text-[13px] text-slate-300">
      <span className="font-mono text-[12px] text-slate-500">{fmtTime(item.ts)}</span>
      <span
        className="rounded px-1.5 py-0.5 text-[11px] font-medium"
        style={{ color: color[item.kind] || C.cyan, background: `${color[item.kind] || C.cyan}1A` }}
      >
        {kindLabel[item.kind] || item.kind}
      </span>
      <span className="max-w-[560px] truncate">{item.title}</span>
      <HashBadge hash={item.hash} />
      <span className="text-slate-700">/</span>
    </span>
  );
}

export default function ScreenClient() {
  const { data, online, loading, error, lastSuccessAt, refresh } = useScreenPolling<ScreenOverview>(
    "/api/screen/overview",
    POLL_MS,
  );
  const [scene, setScene] = useState(0);
  const [autoRotate, setAutoRotate] = useState(true);
  const [layout, setLayout] = useState<"stage" | "flow">("stage");
  const [scale, setScale] = useState(1);
  const [clock, setClock] = useState("");
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [showNotes, setShowNotes] = useState(false);
  const [drawer, setDrawer] = useState<DrawerState | null>(null);
  const [detail, setDetail] = useState<ScreenObjectDetail | null>(null);
  const [detailErr, setDetailErr] = useState<string | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);

  // 1920×1080 固定舞台自适应缩放（投屏零折行错位）
  useEffect(() => {
    const onResize = () => {
      setScale(Math.min(window.innerWidth / 1920, window.innerHeight / 1080));
    };
    onResize();
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  // 本地时钟（仅客户端，避免 SSR 水合不一致）
  useEffect(() => {
    const tick = () => {
      const d = new Date();
      setClock(
        `${d.getMonth() + 1}月${d.getDate()}日 ${d.toLocaleTimeString("zh-CN", {
          hour12: false,
          hour: "2-digit",
          minute: "2-digit",
          second: "2-digit",
        })}`,
      );
    };
    tick();
    const t = setInterval(tick, 1000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    const onFs = () => setIsFullscreen(!!document.fullscreenElement);
    document.addEventListener("fullscreenchange", onFs);
    return () => document.removeEventListener("fullscreenchange", onFs);
  }, []);

  const toggleFullscreen = useCallback(async () => {
    try {
      if (document.fullscreenElement) {
        await document.exitFullscreen();
      } else {
        await document.documentElement.requestFullscreen();
      }
    } catch {
      /* 浏览器拒绝全屏时静默，用户可继续缩放舞台模式 */
    }
  }, []);

  // 自动轮播：暂停于口径弹窗/对象抽屉，手动切换场景也重置计时
  useEffect(() => {
    if (!autoRotate || showNotes || drawer) return;
    const t = setTimeout(() => {
      if (!document.hidden) setScene((s) => (s + 1) % SCENES.length);
    }, ROTATE_MS);
    return () => clearTimeout(t);
  }, [autoRotate, showNotes, drawer, scene]);

  // 键盘快捷键：1-4 切场景，空格暂停/继续轮播，F 全屏，Esc 关闭浮层
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)) return;
      if (e.key >= "1" && e.key <= "4") {
        setScene(Number(e.key) - 1);
      } else if (e.key === " ") {
        e.preventDefault();
        setAutoRotate((v) => !v);
      } else if (e.key.toLowerCase() === "f") {
        void toggleFullscreen();
      } else if (e.key === "Escape") {
        if (drawer) setDrawer(null);
        else if (showNotes) setShowNotes(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drawer, showNotes, toggleFullscreen]);

  // 对象下钻：调用真实本体对象详情接口（需登录会话）
  useEffect(() => {
    if (!drawer) return;
    const controller = new AbortController();
    setDetail(null);
    setDetailErr(null);
    setDetailLoading(true);
    fetchScreenJson<ScreenObjectDetail>(
      `/api/ontology/objects/${encodeURIComponent(drawer.key)}`,
      controller.signal,
    )
      .then((res) => {
        if (!controller.signal.aborted) setDetail(res);
      })
      .catch((err) => {
        if (!controller.signal.aborted) {
          setDetailErr(err instanceof Error ? err.message : "详情加载失败");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setDetailLoading(false);
      });
    return () => controller.abort();
  }, [drawer]);

  const openObject = useCallback((key: string, label: string) => {
    setDrawer({ key, label });
  }, []);

  const overviewNode = useMemo(() => {
    if (!drawer || !data?.ontology.nodes) return null;
    return data.ontology.nodes.find((n) => n.key === drawer.key) || null;
  }, [drawer, data]);

  const activeData = data;
  const renderScene = (index: number) => {
    if (!activeData) return null;
    switch (index) {
      case 0:
        return <SceneOverview data={activeData} onOpenObject={openObject} />;
      case 1:
        return <SceneOntology data={activeData} onOpenObject={openObject} />;
      case 2:
        return <SceneHpcv data={activeData} onOpenObject={openObject} />;
      default:
        return <SceneMarket data={activeData} onOpenObject={openObject} />;
    }
  };

  const header = (
    <header className="flex h-[72px] shrink-0 items-center justify-between gap-4 border-b border-[#38BDF8]/10 px-5">
      <div className="flex min-w-0 items-center gap-3">
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#38BDF8]/15 text-[#38BDF8]">
          <Activity className="h-5 w-5" />
        </span>
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <h1 className="truncate text-[22px] font-bold tracking-wide text-slate-50">
              浙江电信 · 医疗数链平台
            </h1>
            <span className="rounded border border-[#38BDF8]/30 bg-[#38BDF8]/10 px-1.5 py-0.5 text-[11px] font-medium text-[#7DD3FC]">
              动态指挥舱
            </span>
            {data?.ontology.schema_version ? (
              <span className="rounded border border-white/10 bg-white/5 px-1.5 py-0.5 text-[11px] text-slate-400">
                本体 {data.ontology.schema_version}
              </span>
            ) : null}
          </div>
          <div className="mt-0.5 flex items-center gap-3 text-[12px] text-slate-400">
            <span>真实数据实时聚合 · 无 PHI · 无伪造演示数据</span>
            {data?.demo_mode ? (
              <span className="rounded-full border border-[#A78BFA]/30 bg-[#A78BFA]/10 px-2 py-0.5 text-[11px] text-[#C4B5FD]">
                演示模式口径
              </span>
            ) : null}
          </div>
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-2">
        <div
          className={`flex items-center gap-2 rounded-lg border px-3 py-1.5 text-[12px] ${
            online
              ? "border-[#34D399]/25 bg-[#34D399]/10 text-[#6EE7B7]"
              : "border-[#F87171]/35 bg-[#F87171]/10 text-[#FCA5A5]"
          }`}
        >
          <span
            className={`h-2 w-2 rounded-full ${
              online ? "animate-pulse bg-[#34D399]" : "bg-[#F87171]"
            }`}
          />
          <span>{online ? "实时在线" : "连接中断 · 展示最后真实快照"}</span>
          <span className="font-mono text-[11px] opacity-80">
            {lastSuccessAt ? `更新 ${lastSuccessAt.toLocaleTimeString("zh-CN", { hour12: false })}` : "等待数据"}
          </span>
        </div>

        <button
          type="button"
          onClick={refresh}
          title="立即刷新"
          className="flex h-9 w-9 items-center justify-center rounded-lg border border-white/10 bg-white/5 text-slate-300 transition hover:border-[#38BDF8]/40 hover:text-[#38BDF8]"
        >
          <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
        </button>
        <button
          type="button"
          onClick={() => setAutoRotate((v) => !v)}
          title={autoRotate ? "暂停自动轮播（空格）" : "继续自动轮播（空格）"}
          className={`flex h-9 items-center gap-1.5 rounded-lg border px-3 text-[12px] transition ${
            autoRotate
              ? "border-[#38BDF8]/35 bg-[#38BDF8]/10 text-[#7DD3FC]"
              : "border-white/10 bg-white/5 text-slate-400"
          }`}
        >
          {autoRotate ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
          {autoRotate ? "轮播中" : "已暂停"}
        </button>
        <button
          type="button"
          onClick={() => setLayout((v) => (v === "stage" ? "flow" : "stage"))}
          title={layout === "stage" ? "切换为流式自适应布局" : "切换为 1920×1080 投屏舞台"}
          className="flex h-9 items-center gap-1.5 rounded-lg border border-white/10 bg-white/5 px-3 text-[12px] text-slate-300 transition hover:border-[#38BDF8]/40 hover:text-[#38BDF8]"
        >
          {layout === "stage" ? <LayoutGrid className="h-3.5 w-3.5" /> : <Monitor className="h-3.5 w-3.5" />}
          {layout === "stage" ? "流式布局" : "投屏舞台"}
        </button>
        <button
          type="button"
          onClick={() => void toggleFullscreen()}
          title="全屏（F）"
          className="flex h-9 w-9 items-center justify-center rounded-lg border border-white/10 bg-white/5 text-slate-300 transition hover:border-[#38BDF8]/40 hover:text-[#38BDF8]"
        >
          {isFullscreen ? <Minimize2 className="h-4 w-4" /> : <Maximize2 className="h-4 w-4" />}
        </button>
        <button
          type="button"
          onClick={() => setShowNotes(true)}
          title="口径与数据来源说明"
          className="flex h-9 items-center gap-1.5 rounded-lg border border-[#F59E0B]/30 bg-[#F59E0B]/10 px-3 text-[12px] text-[#FCD34D] transition hover:bg-[#F59E0B]/20"
        >
          <Info className="h-3.5 w-3.5" />
          口径说明
        </button>
        <Link
          href="/"
          className="flex h-9 items-center gap-1.5 rounded-lg border border-white/10 bg-white/5 px-3 text-[12px] text-slate-300 transition hover:border-[#38BDF8]/40 hover:text-[#38BDF8]"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          返回平台
        </Link>
      </div>
    </header>
  );

  const tabs = (
    <nav className="flex h-[48px] shrink-0 items-center justify-between gap-4 border-b border-white/5 px-5">
      <div className="flex h-full items-stretch gap-2">
        {SCENES.map((s, idx) => {
          const active = idx === scene;
          return (
            <button
              key={s.id}
              type="button"
              onClick={() => setScene(idx)}
              className={`relative flex items-center gap-2 px-4 text-[14px] transition ${
                active
                  ? "bg-[#38BDF8]/10 font-semibold text-[#7DD3FC]"
                  : "text-slate-400 hover:bg-white/[0.03] hover:text-slate-200"
              }`}
            >
              <span className="font-mono text-[11px] opacity-70">0{idx + 1}</span>
              {s.label}
              {active && autoRotate && !drawer && !showNotes ? (
                <span
                  key={`progress-${scene}`}
                  className="scene-progress absolute bottom-0 left-0 h-[2px]"
                  style={{ animationDuration: `${ROTATE_MS}ms` }}
                />
              ) : null}
            </button>
          );
        })}
      </div>
      <div className="flex items-center gap-3 text-[12px] text-slate-500">
        <Clock className="h-3.5 w-3.5" />
        <span className="font-mono">{clock || "—"}</span>
        <span className="hidden xl:inline">快捷键：1-4 切场景 · 空格暂停 · F 全屏</span>
      </div>
    </nav>
  );

  const feed = data?.feed || [];
  const ticker = (
    <div className="ticker relative flex h-[76px] shrink-0 items-center gap-4 overflow-hidden border-t border-white/5 bg-[#071320]/90 px-5">
      <div className="flex shrink-0 items-center gap-2 text-[13px] font-semibold text-[#38BDF8]">
        <Radio className="h-4 w-4" />
        实时存证事件流
      </div>
      {feed.length ? (
        <div className="relative min-w-0 flex-1 overflow-hidden">
          <div
            className="ticker-track flex w-max items-center gap-8"
            style={{ animationDuration: `${Math.max(26, feed.length * 5)}s` }}
          >
            {[...feed, ...feed].map((f, idx) => (
              <TickerItem key={`${f.kind}-${idx}`} item={f} />
            ))}
          </div>
        </div>
      ) : (
        <div className="text-[13px] text-slate-500">
          暂无新事件（来自真实库表最新记录；不伪造滚动流水）
        </div>
      )}
      <div className="shrink-0 text-[11px] text-slate-500">悬停暂停</div>
    </div>
  );

  const loadingBlock = !data ? (
    <div className="flex h-full min-h-[420px] flex-col items-center justify-center gap-4 text-slate-300">
      {loading ? (
        <>
          <RefreshCw className="h-7 w-7 animate-spin text-[#38BDF8]" />
          <div className="text-[15px]">正在连接真实数据聚合接口…</div>
          <div className="text-[12px] text-slate-500">GET /api/screen/overview</div>
        </>
      ) : (
        <>
          <div className="text-[16px] font-semibold text-[#FCA5A5]">暂未获取到真实数据</div>
          <div className="text-[13px] text-slate-400">{error || "接口无响应"}</div>
          <button
            type="button"
            onClick={refresh}
            className="rounded-lg border border-[#38BDF8]/40 bg-[#38BDF8]/10 px-4 py-2 text-[13px] text-[#7DD3FC] hover:bg-[#38BDF8]/20"
          >
            重新连接
          </button>
        </>
      )}
    </div>
  ) : null;

  const mainBody = (
    <div className="relative min-h-0 flex-1 p-4">
      {!data ? (
        loadingBlock
      ) : layout === "stage" ? (
        <div className="relative h-full min-h-0">
          {SCENES.map((s, idx) => (
            <div
              key={s.id}
              className={`absolute inset-0 transition-opacity duration-300 ${
                idx === scene ? "opacity-100" : "pointer-events-none opacity-0"
              }`}
            >
              {renderScene(idx)}
            </div>
          ))}
        </div>
      ) : (
        <div className="min-h-[820px]">{renderScene(scene)}</div>
      )}
    </div>
  );

  const stageContent = (
    <div className="relative flex h-full min-h-0 flex-col">
      <div
        className="pointer-events-none absolute inset-0 opacity-70"
        style={{
          backgroundImage:
            "radial-gradient(1100px 520px at 18% -5%, rgba(56,189,248,.14), transparent 62%), radial-gradient(900px 480px at 88% 105%, rgba(45,212,191,.12), transparent 60%)",
        }}
      />
      <div
        className="pointer-events-none absolute inset-0 opacity-40"
        style={{
          backgroundImage:
            "linear-gradient(rgba(148,163,184,.05) 1px, transparent 1px), linear-gradient(90deg, rgba(148,163,184,.05) 1px, transparent 1px)",
          backgroundSize: "48px 48px",
        }}
      />
      <div className="relative z-10 flex h-full min-h-0 flex-col">
        {header}
        {tabs}
        {mainBody}
        {ticker}
      </div>
    </div>
  );

  return (
    <div
      className="fixed inset-0 z-0 overflow-hidden text-slate-100"
      style={{ background: "linear-gradient(180deg, #050D16 0%, #071827 55%, #050D16 100%)" }}
    >
      <style jsx>{`
        .scene-progress {
          background: linear-gradient(90deg, #38bdf8, #2dd4bf);
          animation-name: sceneProgress;
          animation-timing-function: linear;
          animation-fill-mode: forwards;
        }
        @keyframes sceneProgress {
          from {
            width: 0%;
          }
          to {
            width: 100%;
          }
        }
        .ticker-track {
          animation: tickerMove linear infinite;
        }
        .ticker:hover .ticker-track {
          animation-play-state: paused;
        }
        @keyframes tickerMove {
          from {
            transform: translateX(0);
          }
          to {
            transform: translateX(-50%);
          }
        }
        @media (prefers-reduced-motion: reduce) {
          .ticker-track {
            animation: none;
          }
          .scene-progress {
            animation: none;
            width: 100%;
          }
        }
      `}</style>

      {layout === "stage" ? (
        <div
          className="absolute left-1/2 top-1/2 overflow-hidden rounded-2xl border border-[#38BDF8]/10 shadow-[0_0_80px_rgba(0,0,0,.55)]"
          style={{
            width: 1920,
            height: 1080,
            transform: `translate(-50%, -50%) scale(${scale})`,
            background: "linear-gradient(180deg, #050D16 0%, #071827 55%, #050D16 100%)",
          }}
        >
          {stageContent}
        </div>
      ) : (
        <div className="min-h-screen w-full overflow-y-auto">
          <div className="flex min-h-screen flex-col">{stageContent}</div>
        </div>
      )}

      {/* 对象下钻抽屉 */}
      {drawer ? (
        <div className="fixed inset-0 z-40 flex justify-end">
          <button
            type="button"
            aria-label="关闭对象详情"
            onClick={() => setDrawer(null)}
            className="absolute inset-0 bg-black/50 backdrop-blur-[2px]"
          />
          <aside className="relative flex h-full w-[440px] max-w-[94vw] flex-col border-l border-[#38BDF8]/25 bg-[#08192A] shadow-[-12px_0_40px_rgba(0,0,0,.5)]">
            <div className="flex shrink-0 items-start justify-between gap-3 border-b border-white/10 px-5 py-4">
              <div className="min-w-0">
                <div className="text-[12px] uppercase tracking-wider text-[#38BDF8]">本体对象下钻</div>
                <h3 className="mt-1 truncate text-[20px] font-bold text-slate-50">
                  {detail?.label || drawer.label}
                </h3>
                <div className="mt-1 font-mono text-[12px] text-slate-500">{drawer.key}</div>
              </div>
              <button
                type="button"
                onClick={() => setDrawer(null)}
                className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-white/10 text-slate-400 hover:text-slate-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
              {detailLoading ? (
                <div className="flex items-center gap-2 text-[13px] text-slate-400">
                  <RefreshCw className="h-4 w-4 animate-spin" />
                  正在读取对象 schema…
                </div>
              ) : null}
              {detailErr ? (
                <div className="mb-3 rounded-lg border border-[#F59E0B]/25 bg-[#F59E0B]/10 px-3 py-2 text-[12px] text-[#FCD34D]">
                  详情接口未返回（{detailErr}），以下展示聚合概览中的对象信息。
                </div>
              ) : null}

              <div className="grid grid-cols-2 gap-2">
                <div className="rounded-lg border border-white/5 bg-white/[0.02] px-3 py-2">
                  <div className="text-[11px] text-slate-500">对象类型</div>
                  <div className="mt-0.5 text-[14px] text-slate-200">
                    {detail?.kind || overviewNode?.kind || "—"}
                  </div>
                </div>
                <div className="rounded-lg border border-white/5 bg-white/[0.02] px-3 py-2">
                  <div className="text-[11px] text-slate-500">属性数量</div>
                  <div className="mt-0.5 font-mono text-[14px] text-slate-200">
                    {detail?.attributes?.length ?? "—"}
                  </div>
                </div>
              </div>

              {detail?.description ? (
                <p className="mt-3 text-[13px] leading-relaxed text-slate-300">{detail.description}</p>
              ) : null}

              {detail?.primary_tables?.length ? (
                <div className="mt-4">
                  <div className="mb-2 text-[13px] font-semibold text-slate-200">权威源表</div>
                  <div className="flex flex-wrap gap-1.5">
                    {detail.primary_tables.map((t) => {
                      const cnt = data?.ontology.table_counts?.[t];
                      return (
                        <span
                          key={t}
                          className="rounded border border-[#38BDF8]/20 bg-[#38BDF8]/5 px-2 py-1 font-mono text-[12px] text-[#7DD3FC]"
                        >
                          {t}
                          {cnt !== undefined ? ` · ${cnt.toLocaleString("zh-CN")} 行` : ""}
                        </span>
                      );
                    })}
                  </div>
                </div>
              ) : null}

              {detail?.attributes?.length ? (
                <div className="mt-4">
                  <div className="mb-2 flex items-center justify-between text-[13px] font-semibold text-slate-200">
                    <span>属性目录</span>
                    <span className="text-[11px] font-normal text-slate-500">
                      展示前 {Math.min(16, detail.attributes.length)} / 共 {detail.attributes.length} 项
                    </span>
                  </div>
                  <div className="flex flex-col gap-1">
                    {detail.attributes.slice(0, 16).map((a) => (
                      <div
                        key={a.name}
                        className="rounded-lg border border-white/5 bg-white/[0.02] px-3 py-2"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="truncate text-[13px] text-slate-200">
                            {a.label || a.name}
                          </span>
                          <span className="shrink-0 font-mono text-[11px] text-slate-500">
                            {a.dtype || ""}
                          </span>
                        </div>
                        <div className="mt-0.5 truncate font-mono text-[11px] text-slate-500">
                          {a.name}
                          {a.source ? ` · 来源 ${a.source}` : ""}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              ) : null}

              {(detail?.relations_out?.length || detail?.relations_in?.length) ? (
                <div className="mt-4">
                  <div className="mb-2 text-[13px] font-semibold text-slate-200">关联关系</div>
                  <div className="flex flex-col gap-1">
                    {(detail.relations_out || []).slice(0, 6).map((r) => (
                      <div
                        key={`out-${r.key}`}
                        className="flex items-center justify-between rounded-lg border border-white/5 bg-white/[0.02] px-3 py-2 text-[12px]"
                      >
                        <span className="text-slate-300">
                          → {r.target} <span className="text-slate-500">（{r.label || r.key}）</span>
                        </span>
                        <span className="font-mono text-[11px] text-slate-500">出边</span>
                      </div>
                    ))}
                    {(detail.relations_in || []).slice(0, 6).map((r) => (
                      <div
                        key={`in-${r.key}`}
                        className="flex items-center justify-between rounded-lg border border-white/5 bg-white/[0.02] px-3 py-2 text-[12px]"
                      >
                        <span className="text-slate-300">
                          ← {r.source} <span className="text-slate-500">（{r.label || r.key}）</span>
                        </span>
                        <span className="font-mono text-[11px] text-slate-500">入边</span>
                      </div>
                    ))}
                  </div>
                </div>
              ) : null}

              {!detail && !detailLoading && overviewNode ? (
                <div className="mt-4 rounded-lg border border-white/5 bg-white/[0.02] px-3 py-2 text-[13px] text-slate-300">
                  对象：{overviewNode.label}（{overviewNode.key}）· 类型 {overviewNode.kind}
                </div>
              ) : null}

              <Link
                href="/ontology"
                className="mt-5 flex items-center justify-between rounded-lg border border-[#38BDF8]/25 bg-[#38BDF8]/5 px-3 py-2.5 text-[13px] text-[#7DD3FC] hover:bg-[#38BDF8]/10"
              >
                <span>进入 CDM 本体工作台查看完整定义</span>
                <ChevronRight className="h-4 w-4" />
              </Link>
            </div>
          </aside>
        </div>
      ) : null}

      {/* 口径说明弹窗 */}
      {showNotes ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <button
            type="button"
            aria-label="关闭口径说明"
            onClick={() => setShowNotes(false)}
            className="absolute inset-0 bg-black/60 backdrop-blur-sm"
          />
          <div className="relative max-h-[86vh] w-full max-w-[760px] overflow-y-auto rounded-2xl border border-[#38BDF8]/25 bg-[#08192A] p-6 shadow-2xl">
            <div className="flex items-start justify-between gap-4">
              <div>
                <div className="text-[12px] uppercase tracking-wider text-[#38BDF8]">Data Caliber & Sources</div>
                <h3 className="mt-1 text-[22px] font-bold text-slate-50">口径与数据来源说明</h3>
              </div>
              <button
                type="button"
                onClick={() => setShowNotes(false)}
                className="flex h-8 w-8 items-center justify-center rounded-lg border border-white/10 text-slate-400 hover:text-slate-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="mt-4 space-y-3 text-[13px] leading-relaxed text-slate-300">
              <div className="rounded-lg border border-white/5 bg-white/[0.02] px-4 py-3">
                <div className="font-semibold text-slate-100">1. 实时聚合与断连行为</div>
                <p className="mt-1 text-slate-400">
                  大屏只请求后端只读聚合接口 <span className="font-mono text-[#7DD3FC]">GET /api/screen/overview</span>
                  （服务端 {data?.cache_ttl_seconds ?? 15} 秒缓存，前端 {POLL_MS / 1000} 秒轮询，页面隐藏暂停）。
                  接口失败时保留最后一次成功快照并显示「连接中断」与最近更新时间，不生成随机数或伪造实时数据。
                  最近成功时间：{lastSuccessAt ? fmtDateTime(lastSuccessAt.toISOString()) : "尚未成功"}；服务端生成时间：
                  {data?.generated_at ? fmtDateTime(data.generated_at) : "—"}。
                </p>
              </div>
              <div className="rounded-lg border border-white/5 bg-white/[0.02] px-4 py-3">
                <div className="font-semibold text-slate-100">2. 数据口径（两套口径分列，不混用）</div>
                <p className="mt-1 text-slate-400">
                  平台运行指标（本体对象/传播事件、治理资产、联邦任务、交易质保、知识库文档、HPCV 平台演示队列）来自平台真实库表聚合；
                  真实课题口径（κ=0.9085、有效人份 1879/2000、门禁三态 34=28+3+3、胃镜待判读 1201 等）来自医院 2026-12-13 书面确认与
                  2026-12-15 独立核验快照，属于口径陈述而非平台实时库计数。已确认局限绝不并入失败，真实库表为 0 时如实显示 0 或「暂无记录」。
                </p>
              </div>
              <div className="rounded-lg border border-white/5 bg-white/[0.02] px-4 py-3">
                <div className="font-semibold text-slate-100">3. 隐私与最小化披露</div>
                <p className="mt-1 text-slate-400">
                  仅展示聚合计数、白名单元数据与哈希摘要（截断展示）；不含患者姓名、证件号、健康结论、复核意见、事件 payload、申请 manifest 等敏感或自由文本；
                  越权访问日志只返回 401/403 聚合计数，不展示日志明细与来源 IP。
                </p>
              </div>
              <div className="rounded-lg border border-white/5 bg-white/[0.02] px-4 py-3">
                <div className="font-semibold text-slate-100">4. 小样本与免责声明</div>
                <p className="mt-1 text-slate-400">
                  当前运行模式：{data?.demo_mode ? "演示模式（DEMO_MODE=true）" : "生产模式（DEMO_MODE=false）"}。
                  {data?.hpcv.real_caliber?.disclaimer || "真实口径以医院书面确认件为准，行级数据不出院。"}
                  知识库问答内容仅供参考，具体以医保经办机构及定点医疗机构解释为准，不构成医疗建议。
                </p>
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
