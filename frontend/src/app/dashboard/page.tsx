import type { Metadata } from "next";
import ScreenClient from "@/components/screen/screen-client";

export const metadata: Metadata = {
  title: "动态指挥舱 · 浙江电信医疗数链平台",
  description:
    "浙江电信医疗数链平台实时动态指挥舱：本体与变更传播、治理合规、联邦学习存证、数据要素流通与 HPCV 专病链一屏总览。",
};

export default function DashboardPage() {
  return <ScreenClient />;
}
