"use client";

/**
 * 医疗知识库（三期 Agent 化对外页面）
 *
 * 三条医疗约束（docs/医疗知识库完整方案.md）在页面层的落地：
 *  1) 可溯源：每条证据展示引用格式 citation（《标题》（发布日期）· 来源）、
 *     分类/发布日期/来源/相关度，并可「查看原文」回读政策原文整篇；
 *  2) 不确定必须明说：检索或问答无证据时明确提示「知识库未覆盖」，
 *     不展示任何编造内容；
 *  3) 固定免责声明：每次结果底部固定展示后端下发的免责声明。
 *
 * 三种使用方式：
 *  - 政策参谋问答（/api/kb/ask）：慢路判证据 → 回读原文 → 多跳 → 引用作答
 *  - 慢路检索（/api/kb/search mode=slow）：决策模型判断必要证据 + 多跳补证
 *  - 快路检索（/api/kb/search mode=fast）：三路 RRF 快速召回（亚秒级）
 * 慢路内部超时/失败会自动降级快路并在界面标注「已降级」。
 */

import { useCallback, useEffect, useState, type ReactNode } from "react";
import { motion } from "framer-motion";
import {
  AlertTriangle,
  BookOpenCheck,
  Building2,
  ChevronRight,
  CircleHelp,
  Clock,
  FileText,
  Info,
  Layers,
  Library,
  Loader2,
  Quote,
  Search,
  ShieldCheck,
  Sparkles,
} from "lucide-react";

import { ApiStatusIndicator } from "@/components/api-status-indicator";
import { BrandedPageHeader } from "@/components/branded-page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import {
  askKb,
  getKbDoc,
  getKbStats,
  searchKb,
  type KbAskResponse,
  type KbOriginalDoc,
  type KbReference,
  type KbSearchResponse,
  type KbStats,
} from "@/lib/api";
import { cn } from "@/lib/utils";

type QueryMode = "ask" | "slow" | "fast";

const MODES: Array<{
  id: QueryMode;
  label: string;
  hint: string;
  icon: typeof Sparkles;
  waitHint: string;
}> = [
  {
    id: "ask",
    label: "政策参谋问答",
    hint: "证据判别 → 回读原文 → 引用作答",
    icon: Sparkles,
    waitHint: "正在判别证据、回读原文并生成带引用的回答（约 3–8 秒）…",
  },
  {
    id: "slow",
    label: "慢路证据检索",
    hint: "决策模型判断必要证据 + 多跳补证",
    icon: BookOpenCheck,
    waitHint: "正在由决策模型逐条判断必要证据并多跳补证（约 3–8 秒）…",
  },
  {
    id: "fast",
    label: "快路检索",
    hint: "向量 + 全文 + 关键词三路 RRF 召回",
    icon: Search,
    waitHint: "正在检索相关证据…",
  },
];

const EXAMPLES = [
  "定点药店买药能报销吗？",
  "门诊慢特病待遇怎么申请？",
  "异地就医备案怎么办？",
  "大病保险起付线怎么算？",
];

/** 将模型输出里的 **加粗** 渲染为 strong（不引入额外依赖，避免 XSS）。 */
function renderInline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return (
        <strong key={i} className="font-semibold text-slate-900">
          {part.slice(2, -2)}
        </strong>
      );
    }
    return <span key={i}>{part}</span>;
  });
}

/** 回答正文：按行渲染模型输出的 Markdown 子集（标题 / 分隔线 / 列表 / 加粗），保留段落结构。 */
function AnswerBody({ text }: { text: string }) {
  const lines = text.split(/\r?\n/);
  return (
    <div className="space-y-1.5 text-sm leading-7 text-slate-700">
      {lines.map((line, i) => {
        const trimmed = line.trim();
        if (!trimmed) return <div key={i} className="h-1" />;
        // 分隔线（--- / ***）
        if (/^(-{3,}|\*{3,})$/.test(trimmed)) {
          return <hr key={i} className="my-2 border-sky-100" />;
        }
        // Markdown 标题：# / ## / ###
        const heading = trimmed.match(/^(#{1,4})\s+(.+)$/);
        if (heading) {
          const level = heading[1].length;
          const content = renderInline(heading[2]);
          if (level <= 2) {
            return (
              <h4 key={i} className="pt-1 text-[15px] font-bold text-slate-900">
                {content}
              </h4>
            );
          }
          return (
            <h5 key={i} className="pt-0.5 text-sm font-semibold text-slate-800">
              {content}
            </h5>
          );
        }
        // 无序列表：- / * / •
        const bullet = trimmed.match(/^[-*•]\s+(.+)$/);
        if (bullet) {
          return (
            <p key={i} className="flex items-start gap-2 pl-1">
              <span className="mt-[11px] h-1.5 w-1.5 shrink-0 rounded-full bg-cyan-500" />
              <span>{renderInline(bullet[1])}</span>
            </p>
          );
        }
        // 有序列表：保留序号并缩进
        const ordered = trimmed.match(/^(\d+)[.、)]\s+(.+)$/);
        if (ordered) {
          return (
            <p key={i} className="flex items-start gap-2 pl-1">
              <span className="shrink-0 font-semibold text-cyan-700">
                {ordered[1]}.
              </span>
              <span>{renderInline(ordered[2])}</span>
            </p>
          );
        }
        return <p key={i}>{renderInline(trimmed)}</p>;
      })}
    </div>
  );
}

/** 未覆盖提示条（幻觉红线：无证据时只明说未覆盖，不给编造内容）。 */
function NotCoveredBanner({ text }: { text: string }) {
  return (
    <div className="flex items-start gap-3 rounded-2xl border border-amber-200 bg-amber-50/80 px-4 py-3 text-sm leading-6 text-amber-900">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-500" />
      <div>
        <p className="font-semibold">知识库未覆盖该问题</p>
        <p className="mt-0.5 text-amber-800">{text}</p>
      </div>
    </div>
  );
}

/** 单条证据卡片（检索结果与问答参考资料共用）：含引用格式、定位信息与「查看原文」。 */
function EvidenceCard({
  item,
  rank,
  onReadOriginal,
}: {
  item: KbReference;
  rank: number;
  onReadOriginal: (docId: string, title: string) => void;
}) {
  return (
    <div className="rounded-2xl border border-sky-100 bg-white/95 p-4 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex min-w-0 items-start gap-2">
          <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-lg bg-cyan-50 text-xs font-bold text-cyan-700">
            {rank}
          </span>
          <div className="min-w-0">
            <h4 className="text-sm font-semibold text-slate-800">
              {item.title}
            </h4>
            <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500">
              {item.category && (
                <Badge className="border-0 bg-cyan-50 text-[11px] text-cyan-700">
                  {item.category}
                </Badge>
              )}
              {item.publish_date && (
                <span className="flex items-center gap-1">
                  <Clock className="h-3 w-3" />
                  {item.publish_date}
                </span>
              )}
              {item.source && (
                <span className="flex items-center gap-1">
                  <Building2 className="h-3 w-3" />
                  {item.source}
                </span>
              )}
              <span className="text-slate-400">
                相关度 {(item.score * 100).toFixed(0)}%
              </span>
            </div>
          </div>
        </div>
        {item.doc_id && (
          <Button
            variant="outline"
            size="sm"
            className="h-8 shrink-0 gap-1 rounded-lg border-sky-200 text-xs text-cyan-700 hover:bg-cyan-50"
            onClick={() => onReadOriginal(item.doc_id, item.title)}
          >
            <FileText className="h-3.5 w-3.5" />
            查看原文
          </Button>
        )}
      </div>

      <p className="mt-3 whitespace-pre-wrap rounded-xl bg-sky-50/60 px-3 py-2.5 text-sm leading-6 text-slate-700">
        {item.content}
      </p>

      {item.citation && (
        <p className="mt-2 flex items-start gap-1.5 text-xs leading-5 text-slate-500">
          <Quote className="mt-0.5 h-3 w-3 shrink-0 text-cyan-500" />
          <span>
            引用格式：<span className="text-slate-600">{item.citation}</span>
          </span>
        </p>
      )}
    </div>
  );
}

export default function KnowledgePage() {
  const [stats, setStats] = useState<KbStats | null>(null);
  const [statsLoading, setStatsLoading] = useState(true);
  const [statsUnreachable, setStatsUnreachable] = useState(false);

  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<QueryMode>("ask");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [askResult, setAskResult] = useState<KbAskResponse | null>(null);
  const [searchResult, setSearchResult] = useState<KbSearchResponse | null>(null);

  // 原文回读弹窗状态
  const [originalOpen, setOriginalOpen] = useState(false);
  const [originalLoading, setOriginalLoading] = useState(false);
  const [originalError, setOriginalError] = useState<string | null>(null);
  const [originalDoc, setOriginalDoc] = useState<KbOriginalDoc | null>(null);
  const [originalTitle, setOriginalTitle] = useState("");

  useEffect(() => {
    getKbStats()
      .then((data) => {
        if (data) {
          setStats(data);
          setStatsUnreachable(false);
        } else {
          setStatsUnreachable(true);
        }
      })
      .finally(() => setStatsLoading(false));
  }, []);

  const runQuery = useCallback(
    async (rawQuery: string, currentMode: QueryMode) => {
      const q = rawQuery.trim();
      if (!q || loading) return;
      setLoading(true);
      setError(null);
      setAskResult(null);
      setSearchResult(null);
      try {
        if (currentMode === "ask") {
          const data = await askKb(q);
          if (data) {
            setAskResult(data);
          } else {
            setError("知识库问答服务暂不可用或超时，请稍后重试。");
          }
        } else {
          const data = await searchKb(q, { mode: currentMode, top_k: 6 });
          if (data) {
            setSearchResult(data);
          } else {
            setError("知识库检索服务暂不可用，请稍后重试。");
          }
        }
      } finally {
        setLoading(false);
      }
    },
    [loading],
  );

  const openOriginal = useCallback(async (docId: string, title: string) => {
    setOriginalOpen(true);
    setOriginalTitle(title);
    setOriginalDoc(null);
    setOriginalError(null);
    setOriginalLoading(true);
    try {
      const doc = await getKbDoc(docId);
      if (doc) {
        setOriginalDoc(doc);
      } else {
        setOriginalError("原文回读失败，请稍后重试。");
      }
    } finally {
      setOriginalLoading(false);
    }
  }, []);

  const currentMode = MODES.find((m) => m.id === mode) || MODES[0];
  const disclaimer =
    askResult?.disclaimer || searchResult?.disclaimer || stats?.disclaimer || "";

  // 问答结果中的证据：优先 data.references，缺省用 evidence 兜底
  const askReferences: KbReference[] = askResult?.data?.references || [];
  const askCitations: string[] = askResult?.data?.citations || [];
  const askTrace = askResult?.data?.agent_trace;
  const askNotCovered = Boolean(askResult?.data?.not_covered);

  return (
    <div className="didayi-page space-y-5">
      <motion.div
        initial={{ opacity: 0, y: 16 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.35 }}
      >
        <BrandedPageHeader
          title="医疗知识库"
          description="医保政策原文检索与政策参谋问答：每条结论附引用与发布日期，可回读政策原文；知识库未覆盖的问题会明确说明，绝不编造。"
          badge="可溯源 · 有依据"
          status={<ApiStatusIndicator />}
        />
      </motion.div>

      {/* 索引规模统计 */}
      <section className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <Card className="didayi-card">
          <CardContent className="flex items-center gap-3 p-4">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-cyan-50 text-cyan-600">
              <Library className="h-5 w-5" />
            </span>
            <div>
              <p className="text-xs text-slate-500">政策原文</p>
              <p className="text-xl font-bold text-slate-800">
                {statsLoading ? "…" : stats?.total_documents ?? 0}
                <span className="ml-1 text-xs font-normal text-slate-400">篇</span>
              </p>
            </div>
          </CardContent>
        </Card>
        <Card className="didayi-card">
          <CardContent className="flex items-center gap-3 p-4">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-sky-50 text-sky-600">
              <Layers className="h-5 w-5" />
            </span>
            <div>
              <p className="text-xs text-slate-500">知识片段（可溯源）</p>
              <p className="text-xl font-bold text-slate-800">
                {statsLoading ? "…" : stats?.total_chunks ?? 0}
                <span className="ml-1 text-xs font-normal text-slate-400">段</span>
              </p>
            </div>
          </CardContent>
        </Card>
        <Card className="didayi-card">
          <CardContent className="flex items-center gap-3 p-4">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600">
              <ShieldCheck className="h-5 w-5" />
            </span>
            <div>
              <p className="text-xs text-slate-500">政策分类</p>
              <p className="text-xl font-bold text-slate-800">
                {statsLoading ? "…" : stats?.category_count ?? 0}
                <span className="ml-1 text-xs font-normal text-slate-400">类</span>
              </p>
            </div>
          </CardContent>
        </Card>
      </section>

      {!statsLoading && (statsUnreachable || (stats && !stats.available)) && (
        <div className="flex items-start gap-3 rounded-2xl border border-amber-200 bg-amber-50/80 px-4 py-3 text-sm text-amber-900">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-500" />
          <span>
            {statsUnreachable
              ? "知识库服务暂不可用，无法读取索引统计；请确认后端服务已启动后重试。"
              : "知识库索引暂未就绪（可能仍在构建中），检索与问答可能暂时不可用，请稍后刷新重试。"}
          </span>
        </div>
      )}

      {/* 提问区 */}
      <Card className="didayi-card">
        <CardContent className="space-y-4 p-5">
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
            {MODES.map((m) => {
              const Icon = m.icon;
              const active = mode === m.id;
              return (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => setMode(m.id)}
                  className={cn(
                    "flex items-start gap-2.5 rounded-xl border px-3 py-2.5 text-left transition-all",
                    active
                      ? "border-cyan-300 bg-cyan-50/80 shadow-[0_6px_18px_rgba(30,134,185,.12)]"
                      : "border-sky-100 bg-white hover:border-cyan-200 hover:bg-sky-50/50",
                  )}
                >
                  <Icon
                    className={cn(
                      "mt-0.5 h-4 w-4 shrink-0",
                      active ? "text-cyan-600" : "text-slate-400",
                    )}
                  />
                  <span className="min-w-0">
                    <span
                      className={cn(
                        "block text-sm font-semibold",
                        active ? "text-cyan-800" : "text-slate-700",
                      )}
                    >
                      {m.label}
                    </span>
                    <span className="mt-0.5 block text-xs leading-5 text-slate-500">
                      {m.hint}
                    </span>
                  </span>
                </button>
              );
            })}
          </div>

          <form
            className="flex flex-col gap-2 sm:flex-row"
            onSubmit={(e) => {
              e.preventDefault();
              void runQuery(query, mode);
            }}
          >
            <div className="relative flex-1">
              <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <Input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="输入医保政策问题，例如：定点药店买药能报销吗？"
                className="h-11 rounded-xl border-sky-200 pl-9 text-sm"
                maxLength={500}
              />
            </div>
            <Button
              type="submit"
              disabled={loading || !query.trim()}
              className="h-11 gap-1.5 rounded-xl bg-gradient-to-r from-cyan-500 to-sky-500 px-6 text-white shadow-md shadow-cyan-500/20 hover:from-cyan-600 hover:to-sky-600"
            >
              {loading ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : mode === "ask" ? (
                <Sparkles className="h-4 w-4" />
              ) : (
                <Search className="h-4 w-4" />
              )}
              {loading ? "检索中…" : mode === "ask" ? "提问" : "检索证据"}
            </Button>
          </form>

          <div className="flex flex-wrap items-center gap-2">
            <span className="flex items-center gap-1 text-xs text-slate-400">
              <CircleHelp className="h-3.5 w-3.5" />
              试试：
            </span>
            {EXAMPLES.map((ex) => (
              <button
                key={ex}
                type="button"
                disabled={loading}
                onClick={() => {
                  setQuery(ex);
                  void runQuery(ex, mode);
                }}
                className="rounded-full border border-sky-100 bg-sky-50/60 px-3 py-1 text-xs text-sky-700 transition-colors hover:border-cyan-300 hover:bg-cyan-50 disabled:opacity-50"
              >
                {ex}
              </button>
            ))}
          </div>
        </CardContent>
      </Card>

      {/* 加载中 */}
      {loading && (
        <Card className="didayi-card">
          <CardContent className="flex items-center gap-3 p-6 text-sm text-slate-600">
            <Loader2 className="h-5 w-5 animate-spin text-cyan-500" />
            <span>{currentMode.waitHint}</span>
          </CardContent>
        </Card>
      )}

      {/* 请求失败 */}
      {!loading && error && (
        <div className="flex items-start gap-3 rounded-2xl border border-rose-200 bg-rose-50/80 px-4 py-3 text-sm text-rose-800">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-500" />
          <span>{error}</span>
        </div>
      )}

      {/* 政策参谋问答结果 */}
      {!loading && askResult && (
        <motion.section
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.3 }}
          className="space-y-4"
        >
          <Card className="didayi-card">
            <CardContent className="space-y-4 p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="flex items-center gap-2 text-base font-semibold text-slate-800">
                  <Sparkles className="h-4 w-4 text-cyan-600" />
                  政策参谋回答
                </h3>
                <div className="flex flex-wrap items-center gap-1.5">
                  <Badge className="border-0 bg-cyan-50 text-xs text-cyan-700">
                    慢路判证据 + 回读原文
                  </Badge>
                  {askResult.data?.degraded && (
                    <Badge className="border-0 bg-amber-100 text-xs text-amber-800">
                      已降级快路
                    </Badge>
                  )}
                  {askTrace?.hops ? (
                    <Badge className="border-0 bg-slate-100 text-xs text-slate-600">
                      多跳 {askTrace.hops} 轮
                    </Badge>
                  ) : null}
                </div>
              </div>

              {askNotCovered ? (
                <NotCoveredBanner text="该问题在现有政策知识库中没有找到足够依据。建议咨询医保经办机构或主治医生，避免依据不完整信息做决定。" />
              ) : (
                <AnswerBody text={askResult.response} />
              )}

              {/* Agent 执行轨迹（可解释性） */}
              {askTrace && (
                <div className="flex flex-wrap items-center gap-2 rounded-xl bg-slate-50 px-3 py-2 text-xs text-slate-500">
                  <Info className="h-3.5 w-3.5 text-slate-400" />
                  {(askTrace.steps || []).map((step, i) => (
                    <span
                      key={`${step}-${i}`}
                      className="rounded-md bg-white px-2 py-0.5 font-mono text-[11px] text-slate-600 ring-1 ring-slate-200"
                    >
                      {step}
                    </span>
                  ))}
                  <span>证据 {askTrace.evidence_count ?? 0} 条</span>
                  <span>· 回读原文 {askTrace.originals_read ?? 0} 篇</span>
                </div>
              )}

              {/* 固定免责声明（后端统一下发，前端原样展示） */}
              {askResult.disclaimer && !askResult.response.includes(askResult.disclaimer) && (
                <p className="rounded-xl border border-sky-100 bg-sky-50/60 px-3 py-2 text-xs leading-5 text-slate-500">
                  {askResult.disclaimer}
                </p>
              )}
            </CardContent>
          </Card>

          {askCitations.length > 0 && (
            <Card className="didayi-card">
              <CardContent className="space-y-2 p-5">
                <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-800">
                  <Quote className="h-4 w-4 text-cyan-600" />
                  引用来源（{askCitations.length}）
                </h3>
                <ul className="space-y-1.5">
                  {askCitations.map((c) => (
                    <li
                      key={c}
                      className="flex items-start gap-2 text-sm leading-6 text-slate-600"
                    >
                      <ChevronRight className="mt-1 h-3.5 w-3.5 shrink-0 text-cyan-500" />
                      <span>{c}</span>
                    </li>
                  ))}
                </ul>
              </CardContent>
            </Card>
          )}

          {askReferences.length > 0 && (
            <section className="space-y-3">
              <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-700">
                <BookOpenCheck className="h-4 w-4 text-cyan-600" />
                参考证据（{askReferences.length} 条，可回读原文）
              </h3>
              <div className="space-y-3">
                {askReferences.map((ref, i) => (
                  <EvidenceCard
                    key={`${ref.doc_id}-${ref.chunk_id}-${i}`}
                    item={ref}
                    rank={i + 1}
                    onReadOriginal={openOriginal}
                  />
                ))}
              </div>
            </section>
          )}
        </motion.section>
      )}

      {/* 证据检索结果（快路 / 慢路） */}
      {!loading && searchResult && (
        <motion.section
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.3 }}
          className="space-y-4"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-700">
              <BookOpenCheck className="h-4 w-4 text-cyan-600" />
              检索证据（{searchResult.total} 条）
            </h3>
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge className="border-0 bg-cyan-50 text-xs text-cyan-700">
                {searchResult.mode === "slow" ? "慢路 · 决策模型判证据" : "快路 · 三路 RRF"}
              </Badge>
              {searchResult.mode === "slow" && searchResult.hops > 0 && (
                <Badge className="border-0 bg-slate-100 text-xs text-slate-600">
                  多跳 {searchResult.hops} 轮
                </Badge>
              )}
              {searchResult.degraded && (
                <Badge className="border-0 bg-amber-100 text-xs text-amber-800">
                  已降级快路候选
                </Badge>
              )}
            </div>
          </div>

          {searchResult.not_covered || searchResult.results.length === 0 ? (
            <NotCoveredBanner text="换一种说法或补充更具体的医保业务关键词后重试；也可以直接向医保经办机构咨询。" />
          ) : (
            <div className="space-y-3">
              {searchResult.results.map((item, i) => (
                <EvidenceCard
                  key={`${item.doc_id}-${item.chunk_id}-${i}`}
                  item={item}
                  rank={i + 1}
                  onReadOriginal={openOriginal}
                />
              ))}
            </div>
          )}

          {searchResult.disclaimer && (
            <p className="rounded-xl border border-sky-100 bg-sky-50/60 px-3 py-2 text-xs leading-5 text-slate-500">
              {searchResult.disclaimer}
            </p>
          )}
        </motion.section>
      )}

      {/* 初始引导：未发起查询时的能力说明 */}
      {!loading && !askResult && !searchResult && !error && (
        <Card className="didayi-card">
          <CardContent className="grid grid-cols-1 gap-4 p-5 text-sm sm:grid-cols-3">
            <div className="flex items-start gap-2.5">
              <Quote className="mt-0.5 h-4 w-4 shrink-0 text-cyan-600" />
              <div>
                <p className="font-semibold text-slate-700">答案可溯源</p>
                <p className="mt-0.5 text-xs leading-5 text-slate-500">
                  每个结论带《标题》（发布日期）与来源机构，可点击「查看原文」核对整篇政策原文。
                </p>
              </div>
            </div>
            <div className="flex items-start gap-2.5">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-500" />
              <div>
                <p className="font-semibold text-slate-700">不确定就明说</p>
                <p className="mt-0.5 text-xs leading-5 text-slate-500">
                  知识库没有覆盖的问题会明确提示「知识库未覆盖」，不会用编造内容补全。
                </p>
              </div>
            </div>
            <div className="flex items-start gap-2.5">
              <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
              <div>
                <p className="font-semibold text-slate-700">固定免责声明</p>
                <p className="mt-0.5 text-xs leading-5 text-slate-500">
                  所有回答与检索结果均附免责说明，具体以医保经办机构及定点医疗机构解释为准。
                </p>
              </div>
            </div>
          </CardContent>
        </Card>
      )}

      {/* 页面底部固定免责声明 */}
      {disclaimer && (
        <p className="flex items-start gap-1.5 px-1 text-xs leading-5 text-slate-400">
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          {disclaimer}
        </p>
      )}

      {/* 原文回读弹窗 */}
      <Dialog open={originalOpen} onOpenChange={setOriginalOpen}>
        <DialogContent className="max-h-[85vh] max-w-3xl overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="text-lg">
              {originalDoc?.title || originalTitle || "政策原文"}
            </DialogTitle>
            <DialogDescription>
              {originalDoc
                ? [
                    originalDoc.category,
                    originalDoc.publish_date,
                    originalDoc.source,
                    `文档编号 ${originalDoc.doc_id}`,
                  ]
                    .filter(Boolean)
                    .join(" · ")
                : "回读知识库原文整篇"}
            </DialogDescription>
          </DialogHeader>

          {originalLoading ? (
            <div className="flex h-32 items-center justify-center">
              <Loader2 className="h-6 w-6 animate-spin text-cyan-500" />
            </div>
          ) : originalError ? (
            <div className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50/80 px-3 py-2.5 text-sm text-rose-800">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-500" />
              {originalError}
            </div>
          ) : originalDoc ? (
            <div className="space-y-3">
              <div className="max-h-[55vh] overflow-y-auto whitespace-pre-wrap rounded-xl border border-sky-100 bg-sky-50/40 p-4 text-sm leading-7 text-slate-700">
                {originalDoc.content}
              </div>
              {originalDoc.disclaimer && (
                <p className="text-xs leading-5 text-slate-400">
                  {originalDoc.disclaimer}
                </p>
              )}
            </div>
          ) : null}
        </DialogContent>
      </Dialog>
    </div>
  );
}
