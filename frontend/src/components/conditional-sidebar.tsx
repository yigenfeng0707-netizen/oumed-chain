"use client";

import { useState } from "react";
import { Menu } from "lucide-react";
import { Sidebar, SidebarNav } from "@/components/sidebar";
import { usePathname, useRouter } from "next/navigation";
import {
  Sheet,
  SheetContent,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import { Activity, Bell, LogOut } from "lucide-react";
import { useUser } from "@/lib/user-context";
import { ROLE_LABELS, type Role } from "@/lib/rbac";

export function ConditionalSidebar({ children }: { children: React.ReactNode }) {
  const [navOpen, setNavOpen] = useState(false);
  const { currentUser, loggedIn, logoutUser } = useUser();
  const router = useRouter();
  const pathname = usePathname();

  // 动态指挥舱为全屏沉浸式大屏：不渲染业务侧栏与顶栏（仍保留 AuthGate 登录校验）
  if (pathname === "/dashboard") {
    return <>{children}</>;
  }

  return (
    <div className="flex min-h-screen">
      <Sidebar />
      <main className="flex-1 bg-sky-50/70 lg:ml-64">
        {/* 顶部固定栏：小屏汉堡导航 + 品牌标识 + 用户切换器 */}
        <div className="sticky top-0 z-30 flex h-14 items-center justify-between gap-2 border-b border-sky-100/90 bg-white/80 px-3 backdrop-blur-xl sm:px-6 lg:h-[72px] lg:px-7">
          <div className="flex min-w-0 items-center gap-2">
            {/* 小屏（<lg）：汉堡按钮唤起抽屉导航 */}
            <Sheet open={navOpen} onOpenChange={setNavOpen}>
              <SheetTrigger asChild>
                <button
                  aria-label="打开导航菜单"
                  className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-slate-200 text-slate-600 transition-colors hover:bg-slate-100 lg:hidden"
                >
                  <Menu className="h-5 w-5" />
                </button>
              </SheetTrigger>
              <SheetContent side="left" className="w-72 bg-sidebar p-0">
                <SheetTitle className="sr-only">浙江电信·医疗数链平台 导航菜单</SheetTitle>
                <SidebarNav onNavigate={() => setNavOpen(false)} />
              </SheetContent>
            </Sheet>
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-cyan-50 text-cyan-600">
              <Activity className="h-4 w-4" />
            </span>
            <span className="truncate text-sm font-medium text-slate-500">
              浙江电信·医疗数链平台
            </span>
          </div>
          <div className="flex items-center gap-3">
            <button
              aria-label="消息提醒"
              className="relative hidden h-10 w-10 items-center justify-center rounded-xl border border-sky-100 bg-white text-slate-500 shadow-sm transition hover:bg-sky-50 hover:text-cyan-600 sm:flex"
            >
              <Bell className="h-4 w-4" />
              <span className="absolute right-2 top-2 h-1.5 w-1.5 rounded-full bg-[#FF7A59]" />
            </button>
            {loggedIn ? (
              <div className="flex items-center gap-2">
                <div className="hidden text-right sm:block">
                  <div className="max-w-24 truncate text-xs font-medium text-slate-700">
                    {currentUser.name}
                  </div>
                  <div className="text-[10px] text-slate-400">
                    {ROLE_LABELS[currentUser.role as Role] ?? "已登录"}
                  </div>
                </div>
                <button
                  aria-label="退出登录"
                  title="退出登录"
                  onClick={() => { logoutUser(); router.push("/login"); }}
                  className="flex h-10 w-10 items-center justify-center rounded-xl border border-sky-100 bg-white text-slate-500 shadow-sm transition hover:bg-red-50 hover:text-red-500"
                >
                  <LogOut className="h-4 w-4" />
                </button>
              </div>
            ) : (
              <button
                onClick={() => router.push("/login")}
                className="rounded-xl bg-cyan-600 px-4 py-2 text-xs font-medium text-white shadow-sm transition hover:bg-cyan-700"
              >
                登录
              </button>
            )}
          </div>
        </div>
        {children}
      </main>
    </div>
  );
}
