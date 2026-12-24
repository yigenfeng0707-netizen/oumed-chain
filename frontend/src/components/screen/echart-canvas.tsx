"use client";

import { useEffect, useRef } from "react";
import * as echarts from "echarts/core";
import { BarChart, GraphChart, LineChart, PieChart } from "echarts/charts";
import {
  GraphicComponent,
  GridComponent,
  LegendComponent,
  TitleComponent,
  TooltipComponent,
} from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import type { EChartsCoreOption } from "echarts/core";

echarts.use([
  BarChart,
  GraphChart,
  LineChart,
  PieChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  TitleComponent,
  GraphicComponent,
  CanvasRenderer,
]);

export interface EChartClickParams {
  name?: string;
  seriesType?: string;
  data?: unknown;
  dataIndex?: number;
}

interface EChartCanvasProps {
  option: EChartsCoreOption;
  /** true 时全量替换 option（如切换图类型）；默认增量合并，轮询不重排力导图 */
  replace?: boolean;
  className?: string;
  onClick?: (params: EChartClickParams) => void;
}

/**
 * 自绘 ECharts 容器：ResizeObserver 自适应 + 增量 setOption + 卸载 dispose。
 * 避免 echarts-for-react 默认 notMerge 每次轮询重排力导向布局造成抖动。
 */
export function EChartCanvas({ option, replace = false, className, onClick }: EChartCanvasProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);
  const clickRef = useRef<EChartCanvasProps["onClick"]>(onClick);
  clickRef.current = onClick;

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const chart = echarts.init(el, undefined, { renderer: "canvas" });
    chartRef.current = chart;

    const handleClick = (params: EChartClickParams) => {
      clickRef.current?.(params);
    };
    chart.on("click", handleClick as never);

    const ro = new ResizeObserver(() => {
      if (chartRef.current && !chartRef.current.isDisposed()) {
        chartRef.current.resize();
      }
    });
    ro.observe(el);

    return () => {
      ro.disconnect();
      chart.off("click", handleClick as never);
      if (!chart.isDisposed()) chart.dispose();
      chartRef.current = null;
    };
  }, []);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || chart.isDisposed()) return;
    chart.setOption(option, { notMerge: replace, lazyUpdate: true });
  }, [option, replace]);

  return <div ref={containerRef} className={className ?? "h-full w-full"} />;
}
