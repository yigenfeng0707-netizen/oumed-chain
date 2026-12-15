import { redirect } from "next/navigation";

// 可视化大屏（HPCV-GV1.0 驾驶舱）为自包含静态页（public/dashboard/，零外网依赖），
// 本路由仅做跳转，保持侧边栏 /dashboard 入口与静态资源解耦。
export default function DashboardRedirect() {
  redirect("/dashboard/index.html");
}
