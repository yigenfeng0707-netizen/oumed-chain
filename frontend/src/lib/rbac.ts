/**
 * 前端 RBAC：页面-角色矩阵（单一事实来源）。
 *
 * 侧栏过滤（sidebar.tsx）与页面级守卫（role-gate.tsx）共用本矩阵，
 * 保证「看不到」与「进不去」口径一致。角色枚举与后端 app/auth.py ROLES 对齐：
 * member=患者 / doctor=医生 / hospital_admin=医院管理员 / regulator=数据局监管 / operator=平台运营。
 *
 * 双模原则：未登录或无角色（演示用户）全量放行，保持路演零摩擦；
 * 生产态由后端 require_roles 兜底，前端矩阵仅做体验层收敛。
 */

export type Role = "member" | "doctor" | "hospital_admin" | "regulator" | "operator";

/** 管理者侧角色（医院管理员/监管/运营）：全站可见 */
const ADMIN_ROLES: Role[] = ["hospital_admin", "regulator", "operator"];

/** 患者端页面（member 可见；doctor 继承患者端之外另有诊务端） */
const PATIENT_PAGES = [
  "/",
  "/coverage",
  "/health",
  "/body-archive",
  "/eeg",
  "/cancer",
  "/claims",
  "/policy",
  "/knowledge",
  "/security",
] as const;

/** 医生诊务端页面（doctor 额外可见） */
const DOCTOR_PAGES = [
  "/governance",
  "/hpcv",
  "/imaging",
  "/federation",
  "/ontology",
] as const;

/** 管理者专属页面（仅 ADMIN_ROLES） */
const ADMIN_PAGES = ["/marketplace", "/security/data-space", "/admin"] as const;

/** 页面 → 允许角色矩阵（未列出的页面全站可见） */
export const PAGE_ROLES: Record<string, Role[]> = Object.fromEntries([
  ...PATIENT_PAGES.map((p) => [p, ["member", "doctor", ...ADMIN_ROLES]]),
  ...DOCTOR_PAGES.map((p) => [p, ["doctor", ...ADMIN_ROLES]]),
  ...ADMIN_PAGES.map((p) => [p, [...ADMIN_ROLES]]),
]);

/** 角色中文名（顶栏徽章 / 无权提示用） */
export const ROLE_LABELS: Record<Role, string> = {
  member: "患者",
  doctor: "医生",
  hospital_admin: "管理员",
  regulator: "监管",
  operator: "运营",
};

/**
 * 判断角色是否可访问页面。
 * - 无角色（undefined，演示用户）→ 放行（向后兼容路演）
 * - 未收录进矩阵的页面 → 放行
 */
export function pageAllowed(pathname: string, role?: string | null): boolean {
  if (!role) return true;
  const allowed = PAGE_ROLES[pathname];
  if (!allowed) return true;
  return (allowed as string[]).includes(role);
}

/** 登录后按角色分流落点：患者→首页，医生→诊务端（病历治理），管理者→管理后台 */
export function landingForRole(role?: string | null): string {
  if (role === "doctor") return "/governance";
  if (ADMIN_ROLES.includes(role as Role)) return "/admin";
  return "/";
}
