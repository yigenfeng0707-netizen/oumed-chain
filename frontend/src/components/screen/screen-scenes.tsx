"use client";

import { useMemo } from "react";
import {
  Activity,
  Boxes,
  Database,
  FileCheck2,
  Link2,
  Network,
  Share2,
  ShieldCheck,
  Wallet,
} from "lucide-react";
import type { EChartsCoreOption } from "echarts/core";
import type { ScreenOverview } from "@/lib/screen-api";
import { EChartCanvas, type EChartClickParams } from "./echart-canvas";
import { PanelCard, EmptyHint } from "./panel-card";
import {
  C,
  HashBadge,
  KIND_COLORS,
  KpiCard,
  StatusPill,
  baseTooltip,
  fmtDateTime,
  fmtMoney,
  fmtNum,
  fmtTime,
} from "./screen-widgets";

export interface SceneProps {
  data: ScreenOverview;
  onOpenObject: (key: string, label: string) => void;
}

const TABLE_LABELS: Record<string, string> = {
  medical_records: "就诊记录",
  medication_records: "用药记录",
  imaging_records: "影像检查",
  eeg_records: "脑电记录",
  data_authorizations: "数据授权",
};

const LABEL_STATUS_ZH: Record<string, string> = {
  prelabel: "规则预标",
  annotated: "已人工标注",
  arbitrating: "分歧仲裁中",
  certified: "已认证",
};

const EXCHANGE_STATUS_ZH: Record<string, string> = {
  pending: "待审核",
  certified: "认证通过",
  rejected: "已驳回",
  delisted: "已下架",
};

const ADOPTION_ZH: Record<string, string> = {
  adopt: "跨院采用",
  call: "应用调用",
  rate: "临床评分",
};

function sumValues(rec?: Record<string, number> | null): number {
  if (!rec) return 0;
  return Object.values(rec).reduce((a, b) => a + (Number(b) || 0), 0);
}

function tableCountSeries(data: ScreenOverview): { name: string; value: number }[] {
  const tc = data.ontology.table_counts || {};
  return Object.entries(tc)
    .map(([k, v]) => ({ name: TABLE_LABELS[k] || k, value: Number(v) || 0 }))
    .filter((x) => x.value > 0)
    .sort((a, b) => b.value - a.value);
}

function horizontalBarOption(
  items: { name: string; value: number }[],
  color: string,
  unit = "",
): EChartsCoreOption {
  return {
    grid: { left: 8, right: 42, top: 8, bottom: 4, containLabel: true },
    tooltip: { ...baseTooltip(), trigger: "axis", axisPointer: { type: "shadow" } },
    xAxis: {
      type: "value",
      splitLine: { lineStyle: { color: C.grid } },
      axisLabel: { color: C.axis, fontSize: 12 },
      axisLine: { show: false },
    },
    yAxis: {
      type: "category",
      inverse: true,
      data: items.map((i) => i.name),
      axisLabel: { color: C.text, fontSize: 13 },
      axisLine: { show: false },
      axisTick: { show: false },
    },
    series: [
      {
        type: "bar",
        barMaxWidth: 18,
        data: items.map((i) => i.value),
        itemStyle: { color, borderRadius: [0, 6, 6, 0] },
        label: {
          show: true,
          position: "right",
          color: C.text,
          fontSize: 12,
          formatter: (p: { value?: number }) => `${fmtNum(p.value)}${unit}`,
        },
      },
    ],
  };
}

function verticalBarOption(
  items: { name: string; value: number; color?: string }[],
  color: string,
): EChartsCoreOption {
  return {
    grid: { left: 8, right: 12, top: 26, bottom: 6, containLabel: true },
    tooltip: { ...baseTooltip(), trigger: "axis", axisPointer: { type: "shadow" } },
    xAxis: {
      type: "category",
      data: items.map((i) => i.name),
      axisLabel: { color: C.text, fontSize: 12, interval: 0, hideOverlap: true },
      axisLine: { lineStyle: { color: "rgba(148,163,184,0.25)" } },
      axisTick: { show: false },
    },
    yAxis: {
      type: "value",
      minInterval: 1,
      splitLine: { lineStyle: { color: C.grid } },
      axisLabel: { color: C.axis, fontSize: 12 },
    },
    series: [
      {
        type: "bar",
        barMaxWidth: 30,
        data: items.map((i) => ({
          value: i.value,
          itemStyle: { color: i.color || color, borderRadius: [4, 4, 0, 0] },
        })),
        label: { show: true, position: "top", color: C.text, fontSize: 12 },
      },
    ],
  };
}

function StatRow({
  label,
  value,
  accent,
  sub,
}: {
  label: string;
  value: string;
  accent?: string;
  sub?: string;
}) {
  return (
    <div className="flex items-center justify-between gap-3 border-b border-white/5 py-2 last:border-0">
      <div className="min-w-0">
        <div className="truncate text-[13px] text-slate-400">{label}</div>
        {sub ? <div className="truncate text-[11px] text-slate-500">{sub}</div> : null}
      </div>
      <div
        className="shrink-0 font-mono text-[16px] font-semibold"
        style={{ color: accent || C.text }}
      >
        {value}
      </div>
    </div>
  );
}

function EventList({
  items,
  emptyText,
}: {
  items: { title: string; status?: string; hash?: string | null; ts?: string | null }[];
  emptyText: string;
}) {
  if (!items.length) return <EmptyHint text={emptyText} />;
  return (
    <div className="flex h-full min-h-0 flex-col gap-1 overflow-auto pr-1">
      {items.map((it, idx) => (
        <div
          key={`${it.title}-${idx}`}
          className="rounded-lg border border-white/5 bg-white/[0.02] px-3 py-2"
        >
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0 text-[13px] leading-snug text-slate-200">{it.title}</div>
            <span className="shrink-0 font-mono text-[11px] text-slate-500">
              {fmtTime(it.ts)}
            </span>
          </div>
          <div className="mt-1 flex items-center justify-between">
            <span className="text-[11px] text-slate-500">{it.status || "已执行"}</span>
            <HashBadge hash={it.hash} />
          </div>
        </div>
      ))}
    </div>
  );
}

function ChainStatusList({ data }: { data: ScreenOverview }) {
  const ch = data.chains;
  const items = [
    { name: "本体传播事件链", valid: !!ch.propagation?.valid, count: ch.propagation?.count ?? 0 },
    { name: "联邦任务存证链", valid: !!ch.federation?.valid, count: ch.federation?.count ?? 0 },
    { name: "要素交易存证链", valid: !!ch.market?.valid, count: ch.market?.count ?? 0 },
  ];
  return (
    <div className="flex flex-col gap-2">
      {items.map((it) => (
        <div
          key={it.name}
          className="flex items-center justify-between rounded-lg border border-white/5 bg-white/[0.02] px-3 py-2"
        >
          <div>
            <div className="text-[13px] text-slate-300">{it.name}</div>
            <div className="text-[11px] text-slate-500">已校验 {fmtNum(it.count)} 条</div>
          </div>
          <StatusPill ok={it.valid} text={it.valid ? "连续完整" : "发现断链"} />
        </div>
      ))}
    </div>
  );
}

// ----------------------------------------------------------------------
// 场景 1：全域可信流通舱
// ----------------------------------------------------------------------

export function SceneOverview({ data }: SceneProps) {
  const tableItems = useMemo(() => tableCountSeries(data), [data]);
  const tableOption = useMemo(
    () => horizontalBarOption(tableItems, C.cyan),
    [tableItems],
  );

  const flowItems = useMemo(() => {
    const gov = data.governance.governed_records;
    const mk = data.market;
    return [
      { name: "治理资产", value: gov?.total ?? 0 },
      { name: "数据产品", value: mk.products?.total ?? 0 },
      { name: "质保认证", value: mk.exchange?.by_status?.certified ?? 0 },
      { name: "成交笔数", value: mk.transactions?.total ?? 0 },
      { name: "跨院采用/调用", value: sumValues(mk.adoptions?.by_event) },
    ];
  }, [data]);
  const flowOption = useMemo(
    () =>
      horizontalBarOption(
        flowItems.map((i, idx) => ({
          ...i,
          // 用不同色阶体现链路层次
          value: i.value,
        })),
        C.teal,
      ),
    [flowItems],
  );

  const gov = data.governance;
  const rulesActive = gov.rules?.by_status?.active ?? 0;
  const conflictsOpen = gov.conflicts?.by_status?.open ?? 0;
  const triage = gov.triage;
  const anchor = data.chains.anchors?.latest;

  return (
    <div className="flex h-full min-h-0 flex-col gap-3">
      <div className="flex shrink-0 gap-3">
        <KpiCard
          label="本体对象 / 关系"
          value={data.ontology.objects}
          sub={`属性 ${fmtNum(data.ontology.attributes)} · 关系 ${fmtNum(data.ontology.relations)}`}
          accent={C.cyan}
          icon={<Boxes className="h-4 w-4" />}
        />
        <KpiCard
          label="医疗知识库文档"
          value={data.kb.total_documents}
          sub={`知识块 ${fmtNum(data.kb.total_chunks)} · 分类 ${fmtNum(data.kb.category_count)}`}
          accent={C.teal}
          icon={<Database className="h-4 w-4" />}
        />
        <KpiCard
          label="AI 病历治理资产"
          value={gov.governed_records?.total}
          sub={`脱敏 PHI 实体 ${fmtNum(gov.governed_records?.phi_entities)}`}
          accent={C.violet}
          icon={<FileCheck2 className="h-4 w-4" />}
        />
        <KpiCard
          label="本体传播存证事件"
          value={data.chains.propagation?.count}
          sub={data.chains.propagation?.valid ? "链式校验连续完整" : "存在断链，请核查"}
          accent={data.chains.propagation?.valid ? C.green : C.red}
          icon={<Network className="h-4 w-4" />}
        />
        <KpiCard
          label="外部可信时间戳锚定"
          value={data.chains.anchors?.total}
          sub={anchor ? `最新：${anchor.status === "anchored" ? "RFC3161 已锚定" : "离线降级留痕"}` : "尚无锚定记录"}
          accent={C.amber}
          icon={<Link2 className="h-4 w-4" />}
        />
        <KpiCard
          label="大模型服务"
          textValue={data.llm_available ? "在线" : "未接入"}
          sub={`演示模式 ${data.demo_mode ? "开启" : "关闭"} · 刷新 ${data.cache_ttl_seconds}s 缓存`}
          accent={data.llm_available ? C.green : C.amber}
          icon={<Activity className="h-4 w-4" />}
        />
      </div>

      <div className="grid min-h-0 flex-1 grid-cols-12 gap-3">
        <PanelCard
          className="col-span-3"
          title="核心对象权威源数据量"
          subtitle="按 CDM 对象权威表实时 COUNT(*) 聚合"
        >
          {tableItems.length ? (
            <EChartCanvas option={tableOption} />
          ) : (
            <EmptyHint text="权威源表暂无业务数据" />
          )}
        </PanelCard>

        <PanelCard
          className="col-span-6"
          title="数据要素可信流通链路"
          subtitle="治理 → 产品 → 质保 → 交易 → 跨院应用（真实库表计数）"
        >
          <div className="flex h-full min-h-0 flex-col gap-3">
            <div className="grid shrink-0 grid-cols-4 gap-2">
              {[
                { name: "可信底座", a: "本体对象", av: fmtNum(data.ontology.objects), b: "验链", bv: data.chains.propagation?.valid ? "通过" : "异常", color: C.cyan },
                { name: "治理加工", a: "治理资产", av: fmtNum(gov.governed_records?.total), b: "脱敏实体", bv: fmtNum(gov.governed_records?.phi_entities), color: C.violet },
                { name: "合规流通", a: "数据产品", av: fmtNum(data.market.products?.total), b: "质保认证", bv: fmtNum(data.market.exchange?.by_status?.certified), color: C.teal },
                { name: "场景应用", a: "跨院采用/调用", av: fmtNum(sumValues(data.market.adoptions?.by_event)), b: "成交额", bv: fmtMoney(data.market.transactions?.completed_amount), color: C.amber },
              ].map((card, idx) => (
                <div
                  key={card.name}
                  className="relative rounded-lg border border-white/5 bg-white/[0.02] px-3 py-2"
                >
                  <div className="flex items-center justify-between text-[12px] text-slate-400">
                    <span>{card.name}</span>
                    <span className="font-mono text-[11px] text-slate-600">0{idx + 1}</span>
                  </div>
                  <div className="mt-1 flex items-baseline gap-2">
                    <span className="font-mono text-[20px] font-bold" style={{ color: card.color }}>
                      {card.av}
                    </span>
                    <span className="text-[12px] text-slate-400">{card.a}</span>
                  </div>
                  <div className="mt-0.5 text-[12px] text-slate-500">
                    {card.b}：<span className="text-slate-300">{card.bv}</span>
                  </div>
                </div>
              ))}
            </div>
            <div className="min-h-[140px] flex-1">
              <EChartCanvas option={flowOption} />
            </div>
          </div>
        </PanelCard>

        <PanelCard
          className="col-span-3"
          title="治理与运行状态"
          subtitle="平台真实库表聚合 · 不含任何 PHI"
        >
          <div className="flex h-full min-h-0 flex-col">
            <div className="min-h-0 flex-1 overflow-auto pr-1">
              <StatRow label="在线医院租户" value={fmtNum(gov.active_hospitals)} accent={C.cyan} />
              <StatRow
                label="生效治理规则"
                value={fmtNum(rulesActive)}
                accent={C.green}
                sub={`冲突待裁定 ${fmtNum(conflictsOpen)} 项`}
              />
              <StatRow
                label="低置信人工复核队列"
                value={fmtNum(triage?.by_status?.pending)}
                accent={C.amber}
                sub={`分流总数 ${fmtNum(triage?.total)} · 自动通过率 ${((triage?.auto_rate ?? 0) * 100).toFixed(1)}%`}
              />
              <StatRow
                label="越权访问拒绝（401/403）"
                value={fmtNum(gov.access_denials?.count_401_403)}
                accent={C.red}
                sub="仅聚合计数，不展示日志明细"
              />
              <StatRow
                label="链尖锚定状态"
                value={anchor ? (anchor.status === "anchored" ? "已锚定" : "离线留痕") : "—"}
                accent={anchor?.status === "anchored" ? C.green : C.amber}
                sub={anchor ? `覆盖 ${fmtNum(anchor.event_count)} 事件 · ${fmtDateTime(anchor.ts)}` : undefined}
              />
              <StatRow
                label="大模型网关"
                value={data.llm_available ? "可用" : "降级"}
                accent={data.llm_available ? C.green : C.amber}
                sub={data.demo_mode ? "当前为演示模式口径" : "生产模式口径"}
              />
            </div>
            <div className="mt-2 shrink-0 rounded-lg border border-[#38BDF8]/15 bg-[#38BDF8]/5 px-3 py-2 text-[12px] leading-relaxed text-slate-400">
              大屏数据来自真实后端聚合接口（15 秒缓存），断连时保留最后真实快照并明确标注离线时间，不生成随机演示数据。
            </div>
          </div>
        </PanelCard>
      </div>
    </div>
  );
}

// ----------------------------------------------------------------------
// 场景 2：本体与变更传播
// ----------------------------------------------------------------------

export function SceneOntology({ data, onOpenObject }: SceneProps) {
  const tableItems = useMemo(() => tableCountSeries(data), [data]);
  const tableOption = useMemo(() => horizontalBarOption(tableItems, C.violet), [tableItems]);

  const graphOption = useMemo<EChartsCoreOption>(() => {
    const nodes = data.ontology.nodes || [];
    const edges = data.ontology.edges || [];
    const degree: Record<string, number> = {};
    edges.forEach((e) => {
      degree[e.source] = (degree[e.source] || 0) + 1;
      degree[e.target] = (degree[e.target] || 0) + 1;
    });
    const kinds = Array.from(new Set(nodes.map((n) => n.kind)));
    return {
      tooltip: {
        ...baseTooltip(),
        formatter: (p: { data?: { tipLabel?: string; tipKind?: string; tipDeg?: number } }) => {
          const d = p.data;
          if (!d?.tipLabel) return "";
          return `<b>${d.tipLabel}</b><br/><span style="color:#94A3B8">类型：${d.tipKind || "—"} · 关联边 ${d.tipDeg ?? 0}</span><br/><span style="color:#38BDF8">点击查看对象详情</span>`;
        },
      },
      legend: [
        {
          data: kinds,
          textStyle: { color: C.muted, fontSize: 11 },
          itemWidth: 10,
          itemHeight: 10,
          type: "scroll",
          bottom: 0,
          left: 8,
          right: 8,
          pageIconColor: C.cyan,
          pageTextStyle: { color: C.muted },
        },
      ],
      series: [
        {
          type: "graph",
          layout: "force",
          roam: true,
          draggable: true,
          categories: kinds.map((k) => ({
            name: k,
            itemStyle: { color: KIND_COLORS[k] || "#94A3B8" },
          })),
          force: { repulsion: 190, edgeLength: 88, gravity: 0.09 },
          label: {
            show: false,
            color: "#CBD5E1",
            fontSize: 11,
          },
          labelLayout: { hideOverlap: true },
          edgeSymbol: ["none", "arrow"],
          edgeSymbolSize: [0, 6],
          lineStyle: { color: "rgba(148,163,184,0.28)", width: 1.1, curveness: 0.12 },
          emphasis: { focus: "adjacency", lineStyle: { width: 2.2, color: "#38BDF8" } },
          data: nodes.map((n) => {
            const deg = degree[n.key] || 0;
            const isCore = n.key === "patient" || n.key === "cohort_resident";
            return {
              name: n.key,
              tipKey: n.key,
              tipLabel: n.label,
              tipKind: n.kind,
              tipDeg: deg,
              category: kinds.indexOf(n.kind),
              symbolSize: Math.min(42, 13 + deg * 3 + (isCore ? 8 : 0)),
              itemStyle: {
                color: KIND_COLORS[n.kind] || "#94A3B8",
                borderColor: "rgba(226,232,240,0.55)",
                borderWidth: 1,
              },
              label: { show: isCore || deg >= 4 },
            };
          }),
          links: edges.map((e) => ({ source: e.source, target: e.target, value: e.label })),
        },
      ],
    };
  }, [data]);

  const propagationEvents = useMemo(
    () => data.feed.filter((f) => f.kind === "ontology").slice(0, 8),
    [data],
  );

  return (
    <div className="flex h-full min-h-0 flex-col gap-3">
      <div className="flex shrink-0 gap-3">
        <KpiCard label="本体对象" value={data.ontology.objects} sub="CDM 3.0 对象目录" accent={C.cyan} icon={<Boxes className="h-4 w-4" />} />
        <KpiCard label="本体属性" value={data.ontology.attributes} sub="对象字段总数" accent={C.teal} icon={<Database className="h-4 w-4" />} />
        <KpiCard label="本体关系" value={data.ontology.relations} sub="有向关系边" accent={C.violet} icon={<Share2 className="h-4 w-4" />} />
        <KpiCard
          label="传播存证事件"
          value={data.chains.propagation?.count}
          sub={data.chains.propagation?.valid ? "链式校验连续完整" : `断链位置 ${data.chains.propagation?.broken_at || "—"}`}
          accent={data.chains.propagation?.valid ? C.green : C.red}
          icon={<Network className="h-4 w-4" />}
        />
        <KpiCard
          label="本体 Schema 版本"
          textValue={data.ontology.schema_version || "—"}
          sub={data.ontology.fingerprint || ""}
          accent={C.amber}
          icon={<ShieldCheck className="h-4 w-4" />}
        />
        <KpiCard
          label="治理规则 / 冲突"
          textValue={`${fmtNum(data.governance.rules?.by_status?.active)} / ${fmtNum(data.governance.conflicts?.by_status?.open)}`}
          sub="生效规则 / 待裁定冲突"
          accent={C.cyan}
          icon={<FileCheck2 className="h-4 w-4" />}
        />
      </div>

      <div className="grid min-h-0 flex-1 grid-cols-12 gap-3">
        <PanelCard className="col-span-3" title="最近变更传播事件" subtitle="仅展示安全摘要字段，不含 payload/患者引用">
          <EventList items={propagationEvents} emptyText="暂无传播事件" />
        </PanelCard>

        <PanelCard
          className="col-span-6"
          title="本体关系图谱（力导向）"
          subtitle="31 对象 · 35 关系 · 点击节点下钻查看属性与权威源"
        >
          {data.ontology.nodes?.length ? (
            <EChartCanvas
              option={graphOption}
              onClick={(p: EChartClickParams) => {
                const d = p.data as { tipKey?: string; tipLabel?: string } | undefined;
                if (d?.tipKey) onOpenObject(d.tipKey, d.tipLabel || d.tipKey);
              }}
            />
          ) : (
            <EmptyHint text="本体图谱未加载" />
          )}
        </PanelCard>

        <div className="col-span-3 flex min-h-0 flex-col gap-3">
          <PanelCard className="min-h-0 flex-1" title="对象权威源数据量" subtitle="实时库表 COUNT(*)">
            {tableItems.length ? <EChartCanvas option={tableOption} /> : <EmptyHint text="暂无业务数据" />}
          </PanelCard>
          <PanelCard className="shrink-0" title="存证链连续性" subtitle="逐链核对前驱哈希衔接">
            <ChainStatusList data={data} />
          </PanelCard>
        </div>
      </div>
    </div>
  );
}

// ----------------------------------------------------------------------
// 场景 3：联邦网络与 HPCV 专病链
// ----------------------------------------------------------------------

export function SceneHpcv({ data }: SceneProps) {
  const rc = data.hpcv.real_caliber;
  const gates = useMemo(() => rc?.gates || {}, [rc]);
  const cohort = data.hpcv.cohort;

  const realGateOption = useMemo<EChartsCoreOption>(() => {
    const passed = gates.passed ?? 0;
    const limitations = gates.confirmed_limitations ?? 0;
    const failed = gates.failed ?? 0;
    return {
      grid: { left: 8, right: 20, top: 34, bottom: 6, containLabel: true },
      tooltip: { ...baseTooltip(), trigger: "axis", axisPointer: { type: "shadow" } },
      legend: {
        top: 0,
        right: 8,
        textStyle: { color: C.muted, fontSize: 12 },
        itemWidth: 12,
        itemHeight: 8,
      },
      xAxis: {
        type: "value",
        max: gates.total ?? 34,
        splitLine: { lineStyle: { color: C.grid } },
        axisLabel: { color: C.axis, fontSize: 12 },
      },
      yAxis: {
        type: "category",
        data: ["真实门禁 34 项"],
        axisLabel: { color: C.text, fontSize: 13 },
        axisLine: { show: false },
        axisTick: { show: false },
      },
      series: [
        {
          name: "通过",
          type: "bar",
          stack: "gate",
          barWidth: 26,
          data: [passed],
          itemStyle: { color: C.green },
          label: { show: true, color: "#052e1f", fontSize: 12, formatter: "{c}" },
        },
        {
          name: "已确认局限",
          type: "bar",
          stack: "gate",
          data: [limitations],
          itemStyle: { color: C.amber },
          label: { show: true, color: "#3b2600", fontSize: 12, formatter: "{c}" },
        },
        {
          name: "未通过",
          type: "bar",
          stack: "gate",
          data: [failed],
          itemStyle: { color: C.red },
          label: { show: true, color: "#3b0a0a", fontSize: 12, formatter: "{c}" },
        },
      ],
    };
  }, [gates]);

  const cohortItems = useMemo(
    () => [
      { name: "队列居民", value: cohort?.residents ?? 0 },
      { name: "筛查就诊", value: cohort?.visits ?? 0 },
      { name: "有效人份", value: cohort?.valid_persons ?? 0 },
      { name: "内镜检查", value: cohort?.endoscopies ?? 0 },
      { name: "标注总量", value: cohort?.labels_total ?? 0 },
    ],
    [cohort],
  );
  const cohortOption = useMemo(() => horizontalBarOption(cohortItems, C.teal), [cohortItems]);

  const labelItems = useMemo(() => {
    const by = cohort?.labels_by_status || {};
    const order = ["prelabel", "annotated", "arbitrating", "certified"];
    const colors: Record<string, string> = {
      prelabel: C.cyan,
      annotated: C.teal,
      arbitrating: C.amber,
      certified: C.green,
    };
    return order.map((k) => ({
      name: LABEL_STATUS_ZH[k] || k,
      value: by[k] ?? 0,
      color: colors[k],
    }));
  }, [cohort]);
  const labelOption = useMemo(() => verticalBarOption(labelItems, C.cyan), [labelItems]);

  const fedRecent = data.federation.jobs?.recent || [];

  return (
    <div className="flex h-full min-h-0 flex-col gap-3">
      <div className="flex shrink-0 gap-3">
        <KpiCard
          label="联邦学习任务"
          value={data.federation.jobs?.total}
          sub={`完成 ${fmtNum(data.federation.jobs?.by_status?.done)} · 分布式节点 ${fmtNum(data.federation.nodes?.total)}`}
          accent={C.cyan}
          icon={<Share2 className="h-4 w-4" />}
        />
        <KpiCard
          label="最新联邦模型 AUC"
          textValue={data.federation.jobs?.latest_final_auc != null ? data.federation.jobs.latest_final_auc.toFixed(4) : "—"}
          sub={data.federation.jobs?.latest_task ? `任务 ${data.federation.jobs.latest_task}` : "尚无完成记录"}
          accent={C.violet}
          icon={<Activity className="h-4 w-4" />}
        />
        <KpiCard
          label="真实双标一致性 κ"
          textValue={rc?.kappa != null ? rc.kappa.toFixed(4) : "—"}
          sub={`阈值 0.85 · 医院书面核验`}
          accent={C.green}
          icon={<ShieldCheck className="h-4 w-4" />}
        />
        <KpiCard
          label="真实有效人份"
          value={rc?.valid_persons?.count}
          sub={`样本 ${fmtNum(rc?.valid_persons?.total ?? rc?.sample_size)} · ${rc?.dataset_version || ""}`}
          accent={C.teal}
          icon={<Database className="h-4 w-4" />}
        />
        <KpiCard
          label="真实门禁（三态）"
          textValue={`${gates.passed ?? "—"}/${gates.total ?? "—"}`}
          sub={`已确认局限 ${gates.confirmed_limitations ?? 0} · 未通过 ${gates.failed ?? 0}`}
          accent={C.amber}
          icon={<FileCheck2 className="h-4 w-4" />}
        />
        <KpiCard
          label="平台演示门禁"
          textValue={data.hpcv.latest_gate ? `${data.hpcv.latest_gate.passed}/${data.hpcv.latest_gate.total}` : "—"}
          sub={data.hpcv.latest_gate ? `批次 ${data.hpcv.latest_gate.batch_id}` : "尚无门禁记录"}
          accent={C.cyan}
          icon={<Network className="h-4 w-4" />}
        />
      </div>

      <div className="grid min-h-0 flex-1 grid-cols-12 gap-3">
        <PanelCard
          className="col-span-3"
          title="真实课题样例口径"
          subtitle="医院书面核验快照 · 非平台实时库计数"
        >
          <div className="flex h-full min-h-0 flex-col">
            <div className="min-h-0 flex-1 overflow-auto pr-1">
              <StatRow label="数据集版本" value={rc?.dataset_version || "—"} accent={C.cyan} />
              <StatRow label="样本规模" value={fmtNum(rc?.sample_size)} sub="真实课题样例（行级数据不出院）" />
              <StatRow
                label="双标 κ / 一致率"
                value={rc?.kappa != null ? rc.kappa.toFixed(4) : "—"}
                accent={C.green}
                sub="100 份双标 · 5 例仲裁回写"
              />
              <StatRow
                label="有效人份"
                value={`${fmtNum(rc?.valid_persons?.count)} / ${fmtNum(rc?.valid_persons?.total)}`}
                accent={C.teal}
                sub="四项授权齐备且检测有效"
              />
              <StatRow
                label="胃镜待判读"
                value={fmtNum(rc?.endoscopy?.gastro_pending)}
                accent={C.amber}
                sub="真实缺口如实披露，不并入通过项"
              />
              <StatRow label="口径更新日期" value={rc?.updated_at || "—"} sub="随医院书面材料同步" />
            </div>
            <p className="mt-2 shrink-0 rounded-lg border border-[#F59E0B]/20 bg-[#F59E0B]/5 px-3 py-2 text-[12px] leading-relaxed text-slate-400">
              {rc?.disclaimer || "真实口径来自医院书面核验快照；平台实时队列为固定种子模拟演示数据，两套口径分列展示、绝不混用。"}
            </p>
          </div>
        </PanelCard>

        <div className="col-span-6 flex min-h-0 flex-col gap-3">
          <PanelCard
            className="min-h-0 flex-1"
            title="真实门禁三态（34 项）"
            subtitle="通过 28 + 已确认局限 3 + 未通过 3（已确认局限不并入失败）"
          >
            <EChartCanvas option={realGateOption} />
          </PanelCard>
          <PanelCard
            className="min-h-0 flex-1"
            title="平台 HPCV 队列（固定种子模拟演示口径）"
            subtitle="五源归并 → 有效人份 → 内镜 → 标注"
          >
            {sumValues({ a: cohort?.residents ?? 0 }) > 0 ? (
              <EChartCanvas option={cohortOption} />
            ) : (
              <EmptyHint text="平台演示队列暂无数据" />
            )}
          </PanelCard>
        </div>

        <div className="col-span-3 flex min-h-0 flex-col gap-3">
          <PanelCard className="min-h-0 flex-1" title="平台标签状态机分布" subtitle="prelabel → annotating → certified">
            <EChartCanvas option={labelOption} />
          </PanelCard>
          <PanelCard className="min-h-0 flex-1" title="联邦最近任务" subtitle="进程内合成三院基准（固定种子可复现）">
            {fedRecent.length ? (
              <div className="flex h-full min-h-0 flex-col gap-1 overflow-auto pr-1">
                {fedRecent.map((j, i) => (
                  <div
                    key={`${j.task}-${i}`}
                    className="flex items-center justify-between rounded-lg border border-white/5 bg-white/[0.02] px-3 py-2"
                  >
                    <div className="min-w-0">
                      <div className="truncate text-[13px] text-slate-200">{j.task}</div>
                      <div className="text-[11px] text-slate-500">
                        {j.rounds} 轮 · DP σ={j.dp_sigma} · {fmtTime(j.ts)}
                      </div>
                    </div>
                    <div className="flex shrink-0 flex-col items-end gap-1">
                      <StatusPill ok={j.status === "done"} text={j.status === "done" ? "完成" : j.status} />
                      <HashBadge hash={j.hash} />
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <EmptyHint text="暂无联邦任务记录" />
            )}
          </PanelCard>
        </div>
      </div>
    </div>
  );
}

// ----------------------------------------------------------------------
// 场景 4：交易质保存证链
// ----------------------------------------------------------------------

export function SceneMarket({ data }: SceneProps) {
  const mk = data.market;
  const exByStatus = useMemo(() => mk.exchange?.by_status || {}, [mk.exchange]);
  const productsByType = useMemo(() => mk.products?.by_type || {}, [mk.products]);
  const adoptions = mk.adoptions?.by_event || {};
  const anchors = data.chains.anchors;

  const exchangeOption = useMemo<EChartsCoreOption>(() => {
    const order = ["certified", "pending", "rejected", "delisted"];
    const colors: Record<string, string> = {
      certified: C.green,
      pending: C.amber,
      rejected: C.red,
      delisted: C.violet,
    };
    const total = order.reduce((acc, k) => acc + (exByStatus[k] || 0), 0);
    return {
      tooltip: { ...baseTooltip(), trigger: "item" },
      legend: {
        orient: "vertical",
        right: 12,
        top: "middle",
        textStyle: { color: C.muted, fontSize: 12 },
        itemWidth: 10,
        itemHeight: 10,
      },
      series: [
        {
          type: "pie",
          radius: ["48%", "72%"],
          center: ["36%", "52%"],
          avoidLabelOverlap: true,
          itemStyle: { borderColor: "#0B1C2A", borderWidth: 2 },
          label: { show: false },
          data: order.map((k) => ({
            name: EXCHANGE_STATUS_ZH[k],
            value: exByStatus[k] || 0,
            itemStyle: { color: colors[k] },
          })),
          title: {
            show: true,
            text: String(total),
            subtext: "质保申请",
            left: "36%",
            top: "42%",
            textAlign: "center",
            textStyle: { color: C.text, fontSize: 24, fontWeight: 700 },
            subtextStyle: { color: C.muted, fontSize: 12 },
          },
        },
      ],
    };
  }, [exByStatus]);

  const productTypeItems = useMemo(
    () =>
      Object.entries(productsByType)
        .map(([name, value]) => ({ name, value: Number(value) || 0 }))
        .sort((a, b) => b.value - a.value),
    [productsByType],
  );
  const productOption = useMemo(
    () => horizontalBarOption(productTypeItems, C.cyan),
    [productTypeItems],
  );

  const recentApps = mk.exchange?.recent || [];
  const recentTx = mk.transactions?.recent || [];

  return (
    <div className="flex h-full min-h-0 flex-col gap-3">
      <div className="flex shrink-0 gap-3">
        <KpiCard
          label="数据产品"
          value={mk.products?.total}
          sub={`在售 ${fmtNum(mk.products?.on_sale)} · 类型 ${productTypeItems.length}`}
          accent={C.cyan}
          icon={<Boxes className="h-4 w-4" />}
        />
        <KpiCard
          label="质保认证通过"
          value={exByStatus.certified}
          sub={`申请总数 ${fmtNum(mk.exchange?.total)}`}
          accent={C.green}
          icon={<ShieldCheck className="h-4 w-4" />}
        />
        <KpiCard
          label="要素成交笔数"
          value={mk.transactions?.total}
          sub={`成交额 ${fmtMoney(mk.transactions?.completed_amount)}`}
          accent={C.teal}
          icon={<Wallet className="h-4 w-4" />}
        />
        <KpiCard
          label="跨院采用 / 调用"
          value={sumValues(adoptions)}
          sub={`采用 ${fmtNum(adoptions.adopt)} · 调用 ${fmtNum(adoptions.call)} · 评分 ${fmtNum(adoptions.rate)}`}
          accent={C.violet}
          icon={<Share2 className="h-4 w-4" />}
        />
        <KpiCard
          label="外部时间戳锚定"
          value={anchors?.total}
          sub={anchors?.latest ? `最新 ${anchors.latest.status === "anchored" ? "已锚定" : "离线留痕"} · ${fmtDateTime(anchors.latest.ts)}` : "尚无锚定记录"}
          accent={C.amber}
          icon={<Link2 className="h-4 w-4" />}
        />
        <KpiCard
          label="越权访问拒绝"
          value={data.governance.access_denials?.count_401_403}
          sub="401/403 累计计数（不含日志明细）"
          accent={C.red}
          icon={<Activity className="h-4 w-4" />}
        />
      </div>

      <div className="grid min-h-0 flex-1 grid-cols-12 gap-3">
        <div className="col-span-3 flex min-h-0 flex-col gap-3">
          <PanelCard className="min-h-0 flex-1" title="最近质保申请" subtitle="仅展示名称/状态/证书摘要，不含 manifest">
            {recentApps.length ? (
              <div className="flex h-full min-h-0 flex-col gap-1 overflow-auto pr-1">
                {recentApps.map((a, i) => (
                  <div key={`${a.app_name}-${i}`} className="rounded-lg border border-white/5 bg-white/[0.02] px-3 py-2">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="truncate text-[13px] text-slate-200">{a.app_name}</div>
                        <div className="truncate text-[11px] text-slate-500">
                          {a.provider} · {fmtDateTime(a.ts)}
                        </div>
                      </div>
                      <StatusPill ok={a.status === "certified"} text={EXCHANGE_STATUS_ZH[a.status] || a.status} />
                    </div>
                    <div className="mt-1 flex items-center justify-between text-[11px] text-slate-500">
                      <span>{a.self_built ? "一线自建通道" : "第三方应用"}</span>
                      <HashBadge hash={a.hash} />
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <EmptyHint text="暂无质保申请记录" />
            )}
          </PanelCard>
          <PanelCard className="min-h-0 flex-1" title="最近成交流水" subtitle="仅展示产品/金额/状态/哈希摘要">
            {recentTx.length ? (
              <div className="flex h-full min-h-0 flex-col gap-1 overflow-auto pr-1">
                {recentTx.map((t, i) => (
                  <div key={`${t.product_name}-${i}`} className="rounded-lg border border-white/5 bg-white/[0.02] px-3 py-2">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="truncate text-[13px] text-slate-200">{t.product_name}</div>
                        <div className="truncate text-[11px] text-slate-500">
                          {t.buyer} · {fmtDateTime(t.ts)}
                        </div>
                      </div>
                      <span className="shrink-0 font-mono text-[14px] font-semibold text-[#2DD4BF]">
                        {fmtMoney(t.amount)}
                      </span>
                    </div>
                    <div className="mt-1 flex items-center justify-between text-[11px] text-slate-500">
                      <span>{t.status}</span>
                      <HashBadge hash={t.hash} />
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <EmptyHint text="暂无成交记录（真实库表为 0，不伪造流水）" />
            )}
          </PanelCard>
        </div>

        <div className="col-span-6 flex min-h-0 flex-col gap-3">
          <PanelCard className="min-h-0 flex-1" title="质保门状态分布" subtitle="四规则门禁：PHI 零残留 / 评估分线 / 数据分级 / 安全扫描">
            {sumValues(exByStatus) > 0 ? (
              <EChartCanvas option={exchangeOption} />
            ) : (
              <EmptyHint text="暂无质保申请数据" />
            )}
          </PanelCard>
          <PanelCard className="min-h-0 flex-1" title="数据产品类型分布" subtitle="在库产品按 data_type 实时聚合">
            {productTypeItems.length ? (
              <EChartCanvas option={productOption} />
            ) : (
              <EmptyHint text="暂无数据产品" />
            )}
          </PanelCard>
        </div>

        <div className="col-span-3 flex min-h-0 flex-col gap-3">
          <PanelCard className="min-h-0 flex-1" title="存证链与外部锚定" subtitle="链式衔接校验 + RFC3161 时间戳摘要">
            <div className="flex h-full min-h-0 flex-col gap-2 overflow-auto pr-1">
              <ChainStatusList data={data} />
              <div className="rounded-lg border border-white/5 bg-white/[0.02] px-3 py-2">
                <div className="flex items-center justify-between">
                  <span className="text-[13px] text-slate-300">最新链尖锚定</span>
                  <StatusPill
                    ok={anchors?.latest?.status === "anchored"}
                    text={anchors?.latest ? (anchors.latest.status === "anchored" ? "已锚定" : "离线留痕") : "无记录"}
                  />
                </div>
                {anchors?.latest ? (
                  <>
                    <div className="mt-1 font-mono text-[12px] text-slate-400">
                      tip {anchors.latest.tip_hash || "—"}
                    </div>
                    <div className="mt-1 text-[12px] text-slate-500">
                      覆盖 {fmtNum(anchors.latest.event_count)} 事件 · {fmtDateTime(anchors.latest.ts)}
                    </div>
                  </>
                ) : null}
                <div className="mt-1 text-[11px] text-slate-500">
                  已锚定 {fmtNum(anchors?.by_status?.anchored)} 次 · 离线留痕 {fmtNum(anchors?.by_status?.offline)} 次
                </div>
              </div>
            </div>
          </PanelCard>
          <PanelCard className="min-h-0 flex-1" title="治理与合规指标" subtitle="规则演化 / 冲突裁定 / 人工复核队列">
            <div className="flex h-full min-h-0 flex-col overflow-auto pr-1">
              <StatRow
                label="生效治理规则"
                value={fmtNum(data.governance.rules?.by_status?.active)}
                accent={C.green}
                sub={`提案 ${fmtNum(data.governance.rules?.by_status?.proposed)} · 淘汰 ${fmtNum(data.governance.rules?.by_status?.retired)}`}
              />
              <StatRow
                label="待裁定治理冲突"
                value={fmtNum(data.governance.conflicts?.by_status?.open)}
                accent={C.amber}
                sub={`已裁定 ${fmtNum(data.governance.conflicts?.by_status?.adjudicated)} · 驳回 ${fmtNum(data.governance.conflicts?.by_status?.dismissed)}`}
              />
              <StatRow
                label="低置信人工复核队列"
                value={fmtNum(data.governance.triage?.by_status?.pending)}
                accent={C.amber}
                sub={`分流总数 ${fmtNum(data.governance.triage?.total)} · 阈值 ${data.governance.triage?.threshold ?? "—"}`}
              />
              <StatRow
                label="治理资产 / 脱敏实体"
                value={`${fmtNum(data.governance.governed_records?.total)} / ${fmtNum(data.governance.governed_records?.phi_entities)}`}
                accent={C.violet}
              />
              <StatRow
                label="跨院采用构成"
                value={fmtNum(sumValues(adoptions))}
                accent={C.teal}
                sub={Object.entries(adoptions)
                  .map(([k, v]) => `${ADOPTION_ZH[k] || k} ${fmtNum(v)}`)
                  .join(" · ") || "暂无采用记录"}
              />
            </div>
          </PanelCard>
        </div>
      </div>
    </div>
  );
}
