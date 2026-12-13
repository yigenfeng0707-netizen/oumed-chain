"use client";

/**
 * 用户登录/注册页（邮箱 + 密码，分角色注册）。
 *
 * - 登录成功 → loginUser() 全站切换为登录用户（数据联动）→ 按角色分流落点
 *   （患者→首页 / 医生→诊务端 / 管理者→管理后台，见 lib/rbac.ts landingForRole）
 * - 注册三角色：患者自助 / 医生（医院+执业信息+邀请码）/ 管理者（邀请码，平台发放）
 * - 注册即登录（暂不做邮箱验证码）
 * - 全站由 AuthGate 门禁：未登录访问任何页面均重定向到本页
 */

import { useEffect, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { motion } from "framer-motion";
import { Loader2, LogIn, Mail, UserPlus, ShieldCheck, Stethoscope, HeartHandshake, Building2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { DidaYiLogo } from "@/components/didayi-logo";
import { useUser } from "@/lib/user-context";
import { fetchHospitals, loginByEmail, registerByEmail } from "@/lib/auth";
import { landingForRole } from "@/lib/rbac";
import { cn } from "@/lib/utils";

type Mode = "login" | "register";
type RegisterRole = "member" | "doctor" | "hospital_admin";

const REGISTER_ROLES: { value: RegisterRole; label: string; icon: typeof HeartHandshake; hint: string }[] = [
  { value: "member", label: "患者", icon: HeartHandshake, hint: "自助注册，管理个人健康档案" },
  { value: "doctor", label: "医生", icon: Stethoscope, hint: "需所属医院与执业信息" },
  { value: "hospital_admin", label: "管理者", icon: Building2, hint: "需平台发放的邀请码" },
];

export default function LoginPage() {
  const router = useRouter();
  const { loginUser } = useUser();
  const [mode, setMode] = useState<Mode>("login");
  const [role, setRole] = useState<RegisterRole>("member");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [form, setForm] = useState({
    email: "", password: "", name: "",
    hospital_id: "", department: "", title: "", license_no: "", invite_code: "",
  });
  const [hospitals, setHospitals] = useState<{ id: number; name: string }[]>([]);

  // 医生注册：拉取公开医院列表
  useEffect(() => {
    if (mode !== "register" || role !== "doctor" || hospitals.length > 0) return;
    void fetchHospitals().then(setHospitals);
  }, [mode, role, hospitals.length]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const email = form.email.trim();
      const session =
        mode === "login"
          ? await loginByEmail(email, form.password)
          : await registerByEmail({
              email,
              password: form.password,
              name: form.name,
              role,
              ...(role === "doctor" ? {
                hospital_id: Number(form.hospital_id) || undefined,
                department: form.department.trim(),
                title: form.title.trim(),
                license_no: form.license_no.trim(),
                invite_code: form.invite_code.trim(),
              } : {}),
              ...(role === "hospital_admin" ? { invite_code: form.invite_code.trim() } : {}),
            });
      loginUser(session);
      router.push(landingForRole(session.user.role));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "请求失败，请稍后重试");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-gradient-to-br from-slate-50 via-cyan-50/40 to-slate-100 p-4">
      <motion.div
        initial={{ opacity: 0, y: 16 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.35 }}
        className="w-full max-w-md"
      >
        <div className="rounded-2xl border border-slate-200 bg-white p-8 shadow-xl">
          {/* 品牌区 */}
          <div className="mb-6 flex flex-col items-center gap-3 text-center">
            <div className="h-14 w-14 overflow-hidden rounded-2xl bg-cyan-50">
              <DidaYiLogo compact />
            </div>
            <div>
              <h1 className="text-xl font-bold text-slate-900">浙江电信·医疗数链平台</h1>
              <p className="mt-1 text-xs text-slate-500">
                注册后您的健康档案、医保分析与用药记录都将归属此账号
              </p>
            </div>
          </div>

          {/* 模式切换 */}
          <div className="mb-5 grid grid-cols-2 gap-1 rounded-lg bg-slate-100 p-1 text-sm font-medium">
            <button
              type="button"
              onClick={() => { setMode("login"); setError(""); }}
              className={cn(
                "flex items-center justify-center gap-1.5 rounded-md py-2 transition",
                mode === "login" ? "bg-white text-slate-900 shadow-sm" : "text-slate-500 hover:text-slate-700",
              )}
            >
              <LogIn className="h-4 w-4" /> 登录
            </button>
            <button
              type="button"
              onClick={() => { setMode("register"); setError(""); }}
              className={cn(
                "flex items-center justify-center gap-1.5 rounded-md py-2 transition",
                mode === "register" ? "bg-white text-slate-900 shadow-sm" : "text-slate-500 hover:text-slate-700",
              )}
            >
              <UserPlus className="h-4 w-4" /> 注册
            </button>
          </div>

          {/* 注册角色选择（分角色认证：患者 / 医生 / 管理者） */}
          {mode === "register" && (
            <div className="mb-5">
              <div className="grid grid-cols-3 gap-2">
                {REGISTER_ROLES.map(({ value, label, icon: Icon }) => (
                  <button
                    key={value}
                    type="button"
                    onClick={() => { setRole(value); setError(""); }}
                    className={cn(
                      "flex flex-col items-center gap-1 rounded-xl border px-2 py-3 text-xs font-medium transition",
                      role === value
                        ? "border-cyan-500 bg-cyan-50 text-cyan-700 shadow-sm"
                        : "border-slate-200 text-slate-500 hover:border-slate-300 hover:bg-slate-50",
                    )}
                  >
                    <Icon className={cn("h-4 w-4", role === value ? "text-cyan-600" : "text-slate-400")} />
                    {label}
                  </button>
                ))}
              </div>
              <p className="mt-1.5 text-[11px] text-slate-400">
                {REGISTER_ROLES.find((r) => r.value === role)?.hint}
              </p>
            </div>
          )}

          <form className="space-y-4" onSubmit={handleSubmit}>
            <label className="block space-y-1 text-sm">
              <span className="font-medium text-slate-700">邮箱</span>
              <div className="relative">
                <Mail className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                <Input
                  required
                  type="email"
                  autoComplete="email"
                  className="pl-9"
                  placeholder="you@example.com"
                  value={form.email}
                  onChange={(e) => setForm({ ...form, email: e.target.value })}
                />
              </div>
            </label>

            {mode === "register" && (
              <label className="block space-y-1 text-sm">
                <span className="font-medium text-slate-700">
                  姓名 <span className="font-normal text-slate-400">（可选）</span>
                </span>
                <Input
                  maxLength={50}
                  autoComplete="name"
                  placeholder="不填则使用邮箱前缀"
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                />
              </label>
            )}

            {mode === "register" && role === "doctor" && (
              <>
                <label className="block space-y-1 text-sm">
                  <span className="font-medium text-slate-700">所属医院</span>
                  <select
                    required
                    value={form.hospital_id}
                    onChange={(e) => setForm({ ...form, hospital_id: e.target.value })}
                    className="flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                  >
                    <option value="" disabled>请选择医院</option>
                    {hospitals.map((h) => (
                      <option key={h.id} value={h.id}>{h.name}</option>
                    ))}
                  </select>
                </label>
                <div className="grid grid-cols-2 gap-3">
                  <label className="block space-y-1 text-sm">
                    <span className="font-medium text-slate-700">科室</span>
                    <Input
                      required
                      maxLength={50}
                      placeholder="如 呼吸内科"
                      value={form.department}
                      onChange={(e) => setForm({ ...form, department: e.target.value })}
                    />
                  </label>
                  <label className="block space-y-1 text-sm">
                    <span className="font-medium text-slate-700">职称</span>
                    <Input
                      maxLength={50}
                      placeholder="如 主任医师"
                      value={form.title}
                      onChange={(e) => setForm({ ...form, title: e.target.value })}
                    />
                  </label>
                </div>
                <label className="block space-y-1 text-sm">
                  <span className="font-medium text-slate-700">执业证号</span>
                  <Input
                    required
                    maxLength={50}
                    placeholder="医师执业证书编号"
                    value={form.license_no}
                    onChange={(e) => setForm({ ...form, license_no: e.target.value })}
                  />
                </label>
              </>
            )}

            {mode === "register" && (role === "doctor" || role === "hospital_admin") && (
              <label className="block space-y-1 text-sm">
                <span className="font-medium text-slate-700">
                  邀请码
                  <span className="ml-1 font-normal text-slate-400">
                    （{role === "doctor" ? "医生" : "管理者"}邀请码由平台发放）
                  </span>
                </span>
                <Input
                  required
                  placeholder="请输入邀请码"
                  value={form.invite_code}
                  onChange={(e) => setForm({ ...form, invite_code: e.target.value })}
                />
              </label>
            )}

            <label className="block space-y-1 text-sm">
              <span className="font-medium text-slate-700">密码</span>
              <Input
                required
                type="password"
                minLength={mode === "register" ? 8 : undefined}
                autoComplete={mode === "login" ? "current-password" : "new-password"}
                placeholder={mode === "register" ? "至少 8 位" : "请输入密码"}
                value={form.password}
                onChange={(e) => setForm({ ...form, password: e.target.value })}
              />
            </label>

            {error && (
              <p className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-600">{error}</p>
            )}

            <Button type="submit" className="w-full gap-2" disabled={busy}>
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : (mode === "login" ? <LogIn className="h-4 w-4" /> : <UserPlus className="h-4 w-4" />)}
              {busy ? "处理中…" : mode === "login" ? "登录" : "注册并登录"}
            </Button>
          </form>

          <div className="mt-4 flex items-center gap-2 rounded-lg bg-cyan-50/60 px-3 py-2.5 text-[11px] leading-relaxed text-cyan-800">
            <ShieldCheck className="h-4 w-4 shrink-0" />
            <span>
              密码使用 PBKDF2-SHA256 加盐哈希存储，登录凭证为 HMAC 签名 token（24h 有效）。
              不同角色登录后可见页面与权限不同。
            </span>
          </div>
        </div>
      </motion.div>
    </div>
  );
}
