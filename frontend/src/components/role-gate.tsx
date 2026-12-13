"use client";

/**
 * 页面级角色守卫：按路径查 lib/rbac.ts 的 PAGE_ROLES 矩阵，
 * 当前角色无权时渲染「无权访问」卡片（不渲染页面内容）。
 *
 * 与侧栏过滤同口径（同一矩阵），防止患者/医生直接敲 URL 进入管理面；
 * 生产态后端 require_roles 兜底，本组件仅做体验层拦截。
 */

import Link from "next/link";
import { usePathname } from "next/navigation";
import { ShieldAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useUser } from "@/lib/user-context";
import { pageAllowed, ROLE_LABELS, type Role } from "@/lib/rbac";

export function RoleGate({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { currentUser } = useUser();

  if (pageAllowed(pathname, currentUser.role)) return <>{children}</>;

  const roleLabel = ROLE_LABELS[currentUser.role as Role] ?? "未知角色";

  return (
    <div className="flex min-h-[60vh] flex-col items-center justify-center gap-4 p-8">
      <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-red-50">
        <ShieldAlert className="h-7 w-7 text-red-500" />
      </div>
      <div className="text-center">
        <h2 className="text-lg font-semibold text-slate-900">无权访问此页面</h2>
        <p className="mt-1 text-sm text-slate-500">
          当前角色「{roleLabel}」没有该页面的访问权限，如需开通请联系平台管理员。
        </p>
      </div>
      <Button asChild variant="outline" className="gap-2">
        <Link href="/">返回首页</Link>
      </Button>
    </div>
  );
}
