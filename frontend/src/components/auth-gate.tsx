"use client";

/**
 * 认证门禁（P0 认证闭环）：未登录访问任何页面 → 重定向 /login。
 *
 * - 启动时恢复会话的唯一入口：localStorage token → /api/auth/me 校验 → loginUser
 *   （user-context 不再自行恢复，避免双恢复竞态与演示用户闪现）
 * - /login 页面豁免（登录页独立布局，不带侧栏）
 * - token 缺失/失效 → 清会话并回登录页
 */

import { useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { Loader2 } from "lucide-react";
import { DidaYiLogo } from "@/components/didayi-logo";
import { useUser } from "@/lib/user-context";
import { clearAuthSession, fetchCurrentUser, getAuthToken } from "@/lib/auth";

export function AuthGate({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { loginUser } = useUser();
  const [phase, setPhase] = useState<"checking" | "ok">("checking");
  const isLogin = pathname === "/login";

  useEffect(() => {
    if (isLogin) return; // 登录页豁免
    const token = getAuthToken();
    if (!token) {
      router.replace("/login");
      return;
    }
    void (async () => {
      const user = await fetchCurrentUser();
      if (!user) {
        clearAuthSession();
        router.replace("/login");
        return;
      }
      // 会话恢复的唯一入口：校验通过 → 注入全局用户（全站数据联动）
      loginUser({ token, user, expires_in: 86400 });
      setPhase("ok");
    })();
  }, [isLogin, loginUser, router]);

  if (isLogin) return <>{children}</>;

  if (phase !== "ok") {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-4 bg-gradient-to-br from-slate-50 via-cyan-50/40 to-slate-100">
        <div className="h-14 w-14 overflow-hidden rounded-2xl bg-cyan-50">
          <DidaYiLogo compact />
        </div>
        <div className="flex items-center gap-2 text-sm text-slate-500">
          <Loader2 className="h-4 w-4 animate-spin" />
          正在恢复登录会话…
        </div>
      </div>
    );
  }

  return <>{children}</>;
}
