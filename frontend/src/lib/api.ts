// 浙江电信·医疗数链平台 - API 客户端层
// 优先调用后端 API，后端不可用时自动降级为模拟数据

import {
  mockCoverageSummary,
  mockHealthProfile,
  mockPreReviewResult,
  mockClaimsPreReview,
  mockPolicyMatch,
  mockSecurityOverview,
  mockChatResponses,
  type CoverageSummary,
  type HealthProfile,
  type HealthAlert,
  type TrendPoint,
  type OCRResult,
  type PreReviewResult,
  type PolicyMatch,
  type SecurityOverview,
  type EEGSession,
  type EEGHistory,
  type EEGRealtimeChunk,
  type EEGMentalState,
  type EEGPolicyLink,
  mockImagingStudy,
  mockImagingStudyTypes,
  mockImagingRecords,
  mockImagingPolicyLinks,
  type ImagingFindingItem,
  type ImagingReportData,
  type ImagingPolicyLink,
  type ImagingStudyResponse,
  type ImagingStudyTypeInfo,
  type ImagingRecordItem,
  type UserInfo,
} from "./mock-data";

// API 基址规则：
//  - 未设置（本地开发）→ 回退 http://localhost:8000
//  - 显式空字符串（魔搭同域部署）→ 相对路径 /api，由 Next rewrites 代理到后端
//  - 绝对 URL（Render/Vercel/docker-compose）→ 直接使用
const _rawApiBase = process.env.NEXT_PUBLIC_API_URL;
export const API_BASE =
  _rawApiBase === undefined || _rawApiBase === ""
    ? _rawApiBase === undefined
      ? "http://localhost:8000"
      : ""
    : _rawApiBase.trim().replace(/\/+$/, "");

// ==================== API 状态检测 ====================

let _apiReachable: boolean | null = null;

/** 检测后端 API 是否可达（超时 60s，兼容 Render 免费套餐冷启动） */
export async function getApiStatus(): Promise<boolean> {
  try {
    const res = await fetch(`${API_BASE}/api/health`, {
      method: "GET",
      signal: AbortSignal.timeout(60000),
    });
    _apiReachable = res.ok;
  } catch {
    _apiReachable = false;
  }
  return _apiReachable;
}

/** 获取缓存的 API 状态（同步） */
export function getCachedApiStatus(): boolean | null {
  return _apiReachable;
}

// ==================== 通用请求封装 ====================

/** P0 生产鉴权：登录会话存在时统一携带 X-User-Token。
 * 后端 DEMO_MODE=true（默认）时不校验，演示零摩擦；
 * 生产模式（DEMO_MODE=false）强制校验作用域。
 * 注：不直接引 auth.ts（其依赖本文件 API_BASE，避免循环依赖），同键读 localStorage。 */
function authHeaders(): Record<string, string> {
  if (typeof window === "undefined") return {};
  const token = window.localStorage.getItem("oumed_user_token");
  return token ? { "X-User-Token": token } : {};
}

async function apiFetch<T>(
  path: string,
  options?: RequestInit,
): Promise<T | null> {
  try {
    const res = await fetch(`${API_BASE}${path}`, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        ...authHeaders(),
        ...options?.headers,
      },
      signal: options?.signal ?? AbortSignal.timeout(90000),
    });
    if (!res.ok) return null;
    // 防止 Render 冷启动返回 HTML 插页导致 JSON 解析失败
    const contentType = res.headers.get("content-type") || "";
    if (!contentType.includes("application/json")) return null;
    return (await res.json()) as T;
  } catch {
    return null;
  }
}

/** 带 HTTP 状态码的 fetch：403/429/404 等需按状态展示固定中文提示的场景用 */
export async function apiFetchWithStatus<T>(
  path: string,
  options?: RequestInit,
): Promise<{ status: number; data: T | null; detail: string }> {
  try {
    const res = await fetch(`${API_BASE}${path}`, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        ...authHeaders(),
        ...options?.headers,
      },
      signal: options?.signal ?? AbortSignal.timeout(90000),
    });
    const contentType = res.headers.get("content-type") || "";
    if (!contentType.includes("application/json")) {
      return { status: res.status, data: null, detail: "" };
    }
    const body = (await res.json()) as T & { detail?: string };
    if (!res.ok) {
      return { status: res.status, data: null, detail: body?.detail || "" };
    }
    return { status: res.status, data: body as T, detail: "" };
  } catch {
    return { status: 0, data: null, detail: "" };
  }
}

async function apiUpload<T>(
  path: string,
  file: File,
): Promise<T | null> {
  try {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch(`${API_BASE}${path}`, {
      method: "POST",
      headers: authHeaders(),
      body: form,
      signal: AbortSignal.timeout(120000),
    });
    if (!res.ok) return null;
    const contentType = res.headers.get("content-type") || "";
    if (!contentType.includes("application/json")) return null;
    return (await res.json()) as T;
  } catch {
    return null;
  }
}

// ==================== 类型 ====================

export interface ChatRequest {
  message: string;
  user_id: string;
  conversation_id?: string;
  /** 最近对话历史（role+content），后端用于上下文连续性与指代消解 */
  history?: Array<{ role: string; content: string }>;
}

export interface ChatResponse {
  agent_type: string;
  response: string;
  data: Record<string, unknown>;
  suggestions: string[];
  conversation_id?: string;
  evidence?: Array<Record<string, unknown>>;
  user_profile?: { name: string; age: number; insurance_type: string; chronic_diseases: string[] } | null;
}

// ==================== API 函数 ====================

/** 发送聊天消息 */
export async function sendChatMessage(
  req: ChatRequest,
): Promise<ChatResponse> {
  const data = await apiFetch<ChatResponse>("/api/agents/chat", {
    method: "POST",
    body: JSON.stringify(req),
  });

  if (data) return data;

  // 降级：使用模拟数据
  const mock = mockChatResponses[req.message];
  return {
    agent_type: mock?.agent || "数链助手",
    response:
      mock?.content ||
      "收到您的问题，正在为您分析中...我会尽快给出详细解答。",
    data: {},
    suggestions: [],
  };
}

/** 获取权益全景 */
export async function getCoverageSummary(
  userId: string,
): Promise<CoverageSummary> {
  const data = await apiFetch<CoverageSummary & { payment_history_values?: number[] }>(
    `/api/coverage/${userId}`,
  );
  if (data) {
    // 后端真实返回的是对象数组，前端柱状图需要 number[]，做兼容转换
    const ph = data.payment_history as unknown;
    if (Array.isArray(ph) && ph.length > 0 && typeof ph[0] === "object") {
      data.payment_history = (ph as { personal_amount?: number }[]).map(
        (p) => p.personal_amount ?? 0,
      );
    } else if (data.payment_history_values && Array.isArray(data.payment_history_values)) {
      data.payment_history = data.payment_history_values as unknown as number[];
    }
    return data;
  }
  return mockCoverageSummary;
}

/** 获取健康画像 */
export async function getHealthProfile(
  userId: string,
): Promise<HealthProfile> {
  const data = await apiFetch<HealthProfile>(
    `/api/health/${userId}/profile`,
  );
  if (data) return data;
  return mockHealthProfile;
}

/** 获取健康预警 */
export async function getHealthAlerts(
  userId: string,
): Promise<HealthAlert[]> {
  const data = await apiFetch<{ alerts: HealthAlert[] }>(
    `/api/health/${userId}/alerts`,
  );
  if (data?.alerts) return data.alerts;
  return mockHealthProfile.alerts;
}

/** 获取健康趋势 */
export async function getHealthTrends(
  userId: string,
): Promise<TrendPoint[]> {
  const data = await apiFetch<{
    trends?: { monthly_costs: { month: string; amount: number }[] };
    health_trend?: TrendPoint[];
  }>(`/api/health/${userId}/trends`);
  // 优先用后端的 health_trend（真实健康评分趋势）
  if (data?.health_trend && data.health_trend.length > 0) {
    return data.health_trend.map((p) => ({
      month: (p.month || "").slice(5) + "月",
      score: p.score,
    }));
  }
  if (data?.trends?.monthly_costs) {
    return data.trends.monthly_costs.map((p, i) => ({
      month: p.month.slice(5) + "月",
      score: Math.max(50, Math.min(100, 80 - i * 2)),
    }));
  }
  return mockHealthProfile.trend_data;
}

/** 上传发票 OCR 识别 */
export async function uploadReceipt(file: File): Promise<OCRResult | null> {
  const data = await apiUpload<Record<string, unknown>>("/api/claims/ocr", file);
  if (!data) return null;
  // 兼容两种返回格式：后端现状直接返回 OCR 对象；{ ocr_result } 包裹格式作为旧契约兼容
  const wrapped = data.ocr_result as Record<string, unknown> | undefined;
  const r = (wrapped ?? data) as Record<string, unknown>;
  const items = ((r.items as { name: string; amount: number }[]) || []).map((it) => ({
    name: it.name,
    price: Number(it.amount) || 0,
  }));
  // 识别结果无实质内容时返回 null，由调用方决定兜底策略
  if (!r.hospital && items.length === 0 && !r.total_amount) return null;
  return {
    hospital: (r.hospital as string) || "",
    date: (r.date as string) || (r.visit_date as string) || "",
    patient: (r.patient_name as string) || "",
    department: (r.department as string) || (r.diagnosis as string) || "",
    visit_type: (r.visit_type as string) || "",
    items,
    total: Number(r.total_amount) || 0,
    confidence: Number(wrapped ? data.confidence : r.confidence) || 0,
  };
}

/** 报销预审 */
export async function preReviewClaim(
  claimData: Record<string, unknown>,
): Promise<PreReviewResult> {
  const data = await apiFetch<PreReviewResult>("/api/claims/pre-review", {
    method: "POST",
    body: JSON.stringify(claimData),
  });
  if (data) return data;
  return mockPreReviewResult;
}

/** 上传医疗资料给档案管家（图片视觉转录/OCR、PDF 文本层 → 归档回复） */
export interface BodyUploadResult {
  document_id: number | string;
  doc_kind: string;
  filename: string;
  records_added: number;
  agent_response: string;
  disclaimer?: string;
}

export async function uploadBodyDocument(
  userId: string,
  file: File,
): Promise<BodyUploadResult | null> {
  try {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch(`${API_BASE}/api/body/${userId}/upload`, {
      method: "POST",
      headers: authHeaders(),
      body: form,
      // 后端 45s 处理超时 + OCR/视觉转录耗时，预留 120s
      signal: AbortSignal.timeout(120000),
    });
    if (!res.ok) return null;
    const contentType = res.headers.get("content-type") || "";
    if (!contentType.includes("application/json")) return null;
    return (await res.json()) as BodyUploadResult;
  } catch {
    return null;
  }
}

// ==================== 药品卫士（药品拍照识别） ====================

export interface DrugInfo {
  generic_name: string;
  brand_name: string;
  spec: string;
  dosage_form: string;
  manufacturer: string;
  approval_number: string;
  batch_number: string;
  production_date: string;
  expiry_date: string;
  otc_or_rx: string;
  confidence: number;
  notes: string;
}

export interface DrugInteractionWarning {
  level?: string;
  severity?: string;
  icon?: string;
  title?: string;
  description?: string;
  suggestion?: string;
}

export interface DrugScanResult {
  not_a_drug: boolean;
  detected?: string;
  drug?: DrugInfo;
  category?: string;
  expiry?: { status: string; message: string };
  interactions?: DrugInteractionWarning[];
  source: string;
  confirm_prompt?: string;
  chat_response?: string;
}

/** 拍照识别药品（只读，不写库） */
export async function scanDrug(userId: string, file: File): Promise<DrugScanResult | null> {
  try {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch(
      `${API_BASE}/api/drugs/scan?user_id=${encodeURIComponent(userId)}`,
      {
        method: "POST",
        headers: authHeaders(),
        body: form,
        // 后端 45s 识别超时 + 视觉模型耗时，预留 120s
        signal: AbortSignal.timeout(120000),
      },
    );
    if (!res.ok) return null;
    const contentType = res.headers.get("content-type") || "";
    if (!contentType.includes("application/json")) return null;
    return (await res.json()) as DrugScanResult;
  } catch {
    return null;
  }
}

/** 用户确认后，把扫描到的药品登记到用药记录 */
export async function registerDrug(
  userId: string,
  drug: DrugInfo,
  category?: string,
): Promise<{ registered: boolean; message: string } | null> {
  return apiFetch<{ registered: boolean; message: string }>("/api/drugs/register", {
    method: "POST",
    body: JSON.stringify({ user_id: userId, drug, category: category || null }),
  });
}

/** 获取政策匹配 */
export async function getPolicyMatches(
  userId: string,
): Promise<PolicyMatch> {
  const data = await apiFetch<PolicyMatch>(
    `/api/policy/match/${userId}`,
  );
  if (data) return data;
  return mockPolicyMatch;
}

/** 搜索政策 */
export async function searchPolicies(query: string): Promise<PolicyMatch> {
  const data = await apiFetch<PolicyMatch>("/api/policy/search", {
    method: "POST",
    body: JSON.stringify({ keyword: query }),
  });
  if (data) return data;
  // 降级：在模拟数据中过滤
  const filtered = mockPolicyMatch.policies.filter(
    (p) =>
      p.title.includes(query) ||
      p.category.includes(query) ||
      p.matchReason.includes(query),
  );
  return { ...mockPolicyMatch, policies: filtered };
}

/** 获取数据授权总览 */
export async function getSecurityOverview(
  userId: string,
): Promise<SecurityOverview> {
  const [authData, auditData] = await Promise.all([
    apiFetch<{ authorizations: { data_type: string; authorized_agent: string; is_active: boolean; expires_at: string }[] }>(
      `/api/security/authorizations/${userId}`,
    ),
    apiFetch<{ logs: { action: string; agent: string; data_type: string; timestamp: string; detail: string }[] }>(
      `/api/security/audit-log/${userId}`,
    ),
  ]);

  if (authData || auditData) {
    // 将后端数据映射到前端结构
    const overview = { ...mockSecurityOverview };

    if (authData?.authorizations) {
      overview.active_authorizations = authData.authorizations.filter(
        (a) => a.is_active,
      ).length;
    }

    if (auditData?.logs) {
      overview.audit_log = auditData.logs.map((log) => ({
        time: log.timestamp.replace("T", " ").slice(0, 16),
        agent: log.agent,
        action: log.detail || log.action,
        dataType: log.data_type,
        status: "allowed" as const,
      }));
      overview.today_accesses = overview.audit_log.length;
    }

    return overview;
  }

  return mockSecurityOverview;
}

/** 更新授权 */
export async function updateAuthorization(
  authData: Record<string, unknown>,
): Promise<Record<string, unknown>> {
  const data = await apiFetch<Record<string, unknown>>(
    "/api/security/authorize",
    {
      method: "POST",
      body: JSON.stringify(authData),
    },
  );
  if (data) return data;
  // 降级：返回模拟成功响应
  return { success: true, message: "授权更新成功（模拟）" };
}

// ==================== P2 新增端点 ====================

export interface ProactiveAlert {
  level: "high" | "medium" | "low";
  icon: string;
  title: string;
  description?: string;
  desc?: string;
  suggestion?: string;
  action?: string;
  evidence?: Array<Record<string, unknown>>;
  timestamp?: string;
}

/** 主动健康预警（用户登录触发，体现主动式服务） */
export async function getProactiveAlerts(
  userId: string,
): Promise<ProactiveAlert[]> {
  const data = await apiFetch<{ alerts: ProactiveAlert[]; alert_count: number }>(
    `/api/health/${userId}/proactive-alerts`,
  );
  if (data?.alerts) return data.alerts;
  return [];
}

/** 复合意图对话（多 Agent 协作） */
export async function sendComplexChat(
  req: ChatRequest,
): Promise<ChatResponse & { agents_invoked?: string[]; multi_agent?: boolean; intent_weights?: Array<{ intent: string; weight: number }> }> {
  const data = await apiFetch<
    ChatResponse & { agents_invoked?: string[]; multi_agent?: boolean; intent_weights?: Array<{ intent: string; weight: number }> }
  >("/api/agents/complex-chat", {
    method: "POST",
    body: JSON.stringify(req),
    // 多智能体并行 + 融合在线模式耗时较长（后端总预算 220s），预留 240s 中断时限
    signal: AbortSignal.timeout(240000),
  });
  if (data) return data;
  // 降级到普通 chat
  return sendChatMessage(req);
}

/** 报销流程联合预审：上传完成后 编排智能体 调度 档案管家×报销助手 解读已上传资料 */
export interface PrereviewUploadedResult {
  response: string;
  agents_invoked: string[];
  multi_agent: boolean;
  documents: Array<{ filename: string; archive_kind: string; claim_kind: string; amount: number | null }>;
  total_amount: number | null;
  completeness: Array<{ name: string; status: string }>;
  estimate: Record<string, unknown> | null;
}

export async function prereviewUploaded(userId: string): Promise<PrereviewUploadedResult | null> {
  return apiFetch<PrereviewUploadedResult>(
    `/api/claims/prereview-uploaded?user_id=${encodeURIComponent(userId)}`,
    { method: "POST" },
  );
}

/** 数据安全：获取所有用户（用户切换器用） */
export async function getUsers(): Promise<Array<{ id: number; name: string; age: number; gender: string; city: string; insurance_type: string; employee_status: string }>> {
  const data = await apiFetch<{ users: Array<Record<string, unknown>> }>("/api/users");
  if (data?.users) {
    return data.users as never;
  }
  return [];
}

export type CreateUserRequest = Omit<UserInfo, "id" | "conditions">;

/** 新增用户；成功后可立即用于聊天与数字人体档案。 */
export async function createUser(req: CreateUserRequest): Promise<UserInfo | null> {
  return apiFetch<UserInfo>("/api/users", {
    method: "POST",
    body: JSON.stringify(req),
  });
}

/** 可信数据空间数据流转记录（P2-2 可视化用） */
export async function getDataFlow(userId: string): Promise<{
  user_name: string;
  total_flows: number;
  flows: Array<{
    id: string;
    data_type: string;
    agent: string;
    steps: Array<{ step: string; actor: string; status: string; detail: string; ts: string }>;
  }>;
  principle: string;
} | null> {
  return apiFetch(`/api/security/data-flow/${userId}`);
}

// ==================== EEG 脑电健康（BCI×医保创新） ====================

/** 获取支持的心理状态列表 */
export async function getEEGMentalStates(): Promise<EEGMentalState[]> {
  const data = await apiFetch<{ states: EEGMentalState[] }>(`/api/eeg/states`);
  if (data?.states) return data.states;
  return [
    { key: "relaxed", label: "放松", stress: 20, attention: 50, sleep: 85, cognitive: 30 },
    { key: "focused", label: "专注", stress: 40, attention: 88, sleep: 65, cognitive: 75 },
    { key: "stressed", label: "高压力", stress: 85, attention: 60, sleep: 45, cognitive: 80 },
    { key: "fatigued", label: "疲劳", stress: 50, attention: 30, sleep: 40, cognitive: 35 },
    { key: "sleep_deprived", label: "睡眠不足", stress: 60, attention: 35, sleep: 25, cognitive: 40 },
  ];
}

/** 发起一次 EEG 采集会话 */
export async function createEEGSession(
  userId: string,
  mentalState: string = "auto",
  durationSeconds: number = 4,
): Promise<EEGSession | null> {
  const data = await apiFetch<EEGSession>(
    `/api/eeg/${userId}/session?mental_state=${encodeURIComponent(mentalState)}&duration_seconds=${durationSeconds}`,
    { method: "POST" },
  );
  return data;
}

/** 获取最近一次 EEG 评估 */
export async function getLatestEEG(userId: string): Promise<EEGSession | null> {
  const data = await apiFetch<EEGSession>(`/api/eeg/${userId}/latest`);
  return data;
}

/** 获取 EEG 历史趋势 */
export async function getEEGHistory(userId: string, limit: number = 20): Promise<EEGHistory | null> {
  const data = await apiFetch<EEGHistory>(`/api/eeg/${userId}/history?limit=${limit}`);
  return data;
}

/** 获取实时 EEG 数据块（前端轮询模拟实时采集） */
export async function getEEGRealtime(
  userId: string,
  mentalState: string = "relaxed",
  seed: number = 0,
): Promise<EEGRealtimeChunk | null> {
  const data = await apiFetch<EEGRealtimeChunk>(
    `/api/eeg/${userId}/realtime?mental_state=${encodeURIComponent(mentalState)}&seed=${seed}`,
  );
  return data;
}

/** 获取脑电异常 → 医保政策联动推荐 */
export async function getEEGPolicyLinks(
  userId: string,
): Promise<{ policy_links: EEGPolicyLink[]; summary: string; mental_state_label: string } | null> {
  const data = await apiFetch<{ policy_links: EEGPolicyLink[]; summary: string; mental_state_label: string }>(
    `/api/eeg/${userId}/policy-links`,
  );
  return data;
}

// ---- 真实 EEG 设备接入（LSL / 文件导入） ----

/** LSL EEG 设备连接状态 */
export interface EEGDeviceStatus {
  connected: boolean;
  stream_count: number;
  streams: Array<{
    name: string;
    type: string;
    channel_count: number;
    nominal_srate: number;
    source_id?: string;
  }>;
  pylsl_installed: boolean;
  message: string;
}

/** 检查 LSL EEG 设备连接状态 */
export async function checkEEGDevice(): Promise<EEGDeviceStatus | null> {
  return apiFetch<EEGDeviceStatus>(`/api/eeg/device/check`);
}

/** 从真实 EEG 设备（LSL 流）发起采集会话 */
export async function createEEGSessionFromDevice(
  userId: string,
  durationSeconds: number = 4,
  mentalState: string = "auto",
): Promise<EEGSession | null> {
  const data = await apiFetch<EEGSession>(
    `/api/eeg/${userId}/session-device?duration_seconds=${durationSeconds}&mental_state=${encodeURIComponent(mentalState)}`,
    { method: "POST" },
  );
  return data;
}

/** 导入 EEG 文件（CSV/EDF/TXT）并分析 */
export async function importEEGFile(
  userId: string,
  file: File,
  sampleRate: number = 256,
  mentalState: string = "auto",
): Promise<EEGSession | null> {
  try {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch(
      `${API_BASE}/api/eeg/${userId}/import?sample_rate=${sampleRate}&mental_state=${encodeURIComponent(mentalState)}`,
      {
        method: "POST",
        headers: authHeaders(),
        body: form,
        signal: AbortSignal.timeout(120000),
      },
    );
    if (!res.ok) return null;
    const contentType = res.headers.get("content-type") || "";
    if (!contentType.includes("application/json")) return null;
    return (await res.json()) as EEGSession;
  } catch {
    return null;
  }
}

// ==================== 医学影像 AI 标注（影像卫士） ====================

export interface ImagingAnnotation {
  action: "confirm" | "reject" | "add" | "update";
  index?: number;
  finding_type: string;
  x: number;
  y: number;
  w: number;
  h: number;
  confidence: number;
  severity: string;
  evidence?: string;
}

export interface ImagingReviewResult {
  record_id: number;
  final_findings: ImagingFindingItem[];
  report: ImagingReportData;
  policy_links: ImagingPolicyLink[];
}

/** 获取支持的影像检查类型与病灶类别 */
export async function getImagingStudyTypes(): Promise<Record<string, ImagingStudyTypeInfo> | null> {
  const data = await apiFetch<{ study_types: Record<string, ImagingStudyTypeInfo> }>(
    "/api/imaging/study-types",
  );
  if (data?.study_types) return data.study_types;
  return mockImagingStudyTypes;
}

/** 发起一次影像 AI 分析（合成影像 → 病灶检测 → AI 预标注，可选视觉大模型解读） */
export async function analyzeImaging(
  userId: string,
  studyType: string,
  findingsKeys?: string[],
  seed?: number,
  withVision?: boolean,
): Promise<ImagingStudyResponse | null> {
  const data = await apiFetch<ImagingStudyResponse>(`/api/imaging/${userId}/analyze`, {
    method: "POST",
    body: JSON.stringify({
      study_type: studyType,
      findings_keys: findingsKeys,
      seed,
      with_vision: withVision ?? false,
    }),
  });
  if (data) return data;
  // 降级：返回模拟影像（仅当类型匹配时；否则按类型生成简化版）
  if (studyType !== mockImagingStudy.study_type) {
    return {
      ...mockImagingStudy,
      study_type: studyType,
      study_label: mockImagingStudyTypes[studyType]?.label || studyType,
    };
  }
  return mockImagingStudy;
}

/** 医生复核：提交 AI 标注确认/驳回/新增/修正 */
export async function reviewImaging(
  userId: string,
  recordId: number,
  annotations: ImagingAnnotation[],
): Promise<ImagingReviewResult | null> {
  const data = await apiFetch<ImagingReviewResult>(
    `/api/imaging/${userId}/records/${recordId}/review`,
    {
      method: "POST",
      body: JSON.stringify({ annotations }),
    },
  );
  if (data) return data;
  // 降级：基于本地 findings 计算最终结果
  const base = mockImagingStudy;
  const ops = new Map<number, ImagingAnnotation>();
  annotations.forEach((a, i) => ops.set(i, a));
  const finalFindings: ImagingFindingItem[] = [];
  base.findings.forEach((f, i) => {
    if (!ops.has(i) || ops.get(i)!.action === "confirm") {
      finalFindings.push({ ...f, status: "confirmed" });
    }
  });
  for (const a of annotations.filter((x) => x.action === "add")) {
    finalFindings.push({
      finding_type: a.finding_type,
      label: a.finding_type,
      x: a.x,
      y: a.y,
      w: a.w,
      h: a.h,
      confidence: a.confidence,
      severity: (a.severity as "low" | "medium" | "high") || "medium",
      source: "doctor",
      status: "confirmed",
      evidence: a.evidence,
    });
  }
  return {
    record_id: recordId,
    final_findings: finalFindings,
    report: {
      conclusion: `医师复核完成，共确认 ${finalFindings.length} 处发现。`,
      risk_level: finalFindings.some((f) => f.severity === "high") ? "高风险" : "中风险",
      advice: ["请结合临床资料综合评估", "必要时完善进一步检查"],
      confirmed_count: finalFindings.length,
      pending_count: 0,
      rejected_count: annotations.filter((a) => a.action === "reject").length,
      generated_at: new Date().toISOString(),
      disclaimer: base.disclaimer,
    },
    policy_links: mockImagingPolicyLinks,
  };
}

/** 获取用户影像检查历史 */
export async function getImagingRecords(
  userId: string,
  limit: number = 10,
): Promise<ImagingRecordItem[] | null> {
  const data = await apiFetch<{ records: ImagingRecordItem[] }>(
    `/api/imaging/${userId}/records?limit=${limit}`,
  );
  if (data?.records) return data.records;
  return mockImagingRecords;
}

// ==================== 真实公开数据集（科研验证） ====================

/** 真实 EEG 数据集记录概览（PhysioNet eegmmidb 等） */
export interface RealEEGSessionItem {
  record_id: string;
  source: string;
  mental_state: string;
  mental_state_label: string;
  channels: string[];
  origin_sample_rate: number;
  duration_seconds: number;
  metrics: {
    stress_index?: number;
    attention_index?: number;
    sleep_quality?: number;
    cognitive_load?: number;
    cerebrovascular_risk?: number;
    cognitive_decline_risk?: number;
    [k: string]: unknown;
  } | null;
  alerts_count: number;
  dataset_meta: {
    subject?: string;
    run?: number;
    paradigm?: string;
    license?: string;
    synthetic?: boolean;
    expected_state?: string;
  } | null;
  origin_file: string;
}

export interface RealEEGListResponse {
  total: number;
  returned: number;
  datasets: Record<string, { count: number; updated_at?: string }>;
  sessions: RealEEGSessionItem[];
  note: string;
}

/** 真实 EEG 单条详情（含频段功率/预警/政策联动） */
export interface RealEEGDetail extends RealEEGSessionItem {
  session_id: string;
  band_powers: Record<string, Record<string, number>>;
  avg_band_powers: Record<string, number>;
  alerts: Array<{ title?: string; desc?: string; description?: string; suggestion?: string; level?: string }>;
  policy_links: EEGPolicyLink[];
  summary?: string;
  origin_channels?: string[];
}

/** 获取真实公开 EEG 数据集评估列表 */
export async function getRealEEGSessions(
  source?: string,
  limit = 20,
): Promise<RealEEGListResponse | null> {
  const q = source ? `?source=${encodeURIComponent(source)}&limit=${limit}` : `?limit=${limit}`;
  return apiFetch<RealEEGListResponse>(`/api/eeg/real/list${q}`);
}

/** 获取单条真实 EEG 评估详情 */
export async function getRealEEGDetail(recordId: string): Promise<RealEEGDetail | null> {
  return apiFetch<RealEEGDetail>(`/api/eeg/real/${encodeURIComponent(recordId)}`);
}

/** 真实影像数据集研究概览（Montgomery/Shenzhen/demo） */
export interface RealImagingStudyItem {
  study_id: string;
  study_type: string;
  study_label: string;
  source: string;
  origin_file: string;
  detected_count: number;
  gt_count: number;
  metrics: Record<string, number> | null;
}

export interface RealImagingListResponse {
  total: number;
  returned: number;
  datasets: Record<string, { count: number; updated_at?: string }>;
  studies: RealImagingStudyItem[];
  note: string;
}

/** 真实影像单条详情（含 base64 影像 + AI 检测 + GT + 政策联动） */
export interface RealImagingDetail {
  study_id: string;
  study_type: string;
  study_label: string;
  source: string;
  origin_file: string;
  origin_shape?: [number, number];
  image_base64: string;
  detected_findings: Array<{
    finding_type: string;
    x: number;
    y: number;
    w: number;
    h: number;
    confidence: number;
    severity: string;
    evidence?: string;
  }>;
  gt_findings: Array<{ finding_type: string; x: number; y: number; w: number; h: number }> | null;
  metrics: Record<string, number> | null;
  policy_links: ImagingPolicyLink[];
  vision_interpretation?: string | null;
  vision_available?: boolean;
  disclaimer: string;
}

/** 获取真实公开影像数据集列表 */
export async function getRealImagingStudies(
  studyType?: string,
  source?: string,
  limit = 20,
): Promise<RealImagingListResponse | null> {
  const params: string[] = [`limit=${limit}`];
  if (studyType) params.push(`study_type=${encodeURIComponent(studyType)}`);
  if (source) params.push(`source=${encodeURIComponent(source)}`);
  return apiFetch<RealImagingListResponse>(`/api/imaging/real/list?${params.join("&")}`);
}

/** 获取单条真实影像详情（可选视觉大模型解读） */
export async function getRealImagingDetail(
  studyId: string,
  withVision?: boolean,
): Promise<RealImagingDetail | null> {
  const q = withVision ? "?with_vision=true" : "";
  return apiFetch<RealImagingDetail>(`/api/imaging/real/${encodeURIComponent(studyId)}${q}`);
}

// ==================== 浙江电信·医疗数链平台 · 联邦学习协作 ====================

export interface FederationHospital {
  site: string;
  total: number;
  train: number;
  test: number;
  prevalence: number;
  mean_age: number;
  missing_ef: number;
}

export interface FederationOverview {
  task: string;
  features: string[];
  n_features: number;
  hospitals: FederationHospital[];
  global_test_n: number;
}

export interface FederationJobResult {
  rounds: number;
  local_epochs: number;
  dp_sigma: number;
  clip_norm: number;
  auc_curve: number[];
  final_auc: number;
  per_site: Record<string, { local: number; federated: number }>;
}

export interface FederationJobSummary {
  id: string;
  task: string;
  rounds: number;
  local_epochs: number;
  dp_sigma: number;
  status: string;
  duration_ms: number | null;
  prev_hash: string | null;
  event_hash: string | null;
  created_at: string | null;
}

export interface FederationJobDetail extends FederationJobSummary {
  result: FederationJobResult;
}

export interface FederationBenchmark {
  local_auc: Record<string, number>;
  fed_auc: number;
  fed_curve: number[];
  per_site: Record<string, { local: number; federated: number }>;
  dp: Record<string, { auc: number; label: string }>;
  pooled_oracle_auc: number;
  dataset_info: FederationOverview;
}

/** 医院数据全景（联邦统计口径） */
export async function getFederationOverview(): Promise<FederationOverview | null> {
  return apiFetch<FederationOverview>("/api/federation/overview");
}

/** 发起联邦训练任务（同步执行，秒级） */
export async function createFederationJob(params: {
  rounds: number;
  local_epochs: number;
  dp_sigma: number;
}): Promise<FederationJobDetail | null> {
  return apiFetch<FederationJobDetail>("/api/federation/jobs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(params),
  });
}

/** 最近联邦任务列表（含存证哈希） */
export async function listFederationJobs(limit = 20): Promise<FederationJobSummary[] | null> {
  const data = await apiFetch<{ 0?: FederationJobSummary } & FederationJobSummary[]>(
    `/api/federation/jobs?limit=${limit}`
  );
  return data as FederationJobSummary[] | null;
}

/** 标准基准实验（首次约1分钟，后端缓存） */
export async function getFederationBenchmark(force = false): Promise<FederationBenchmark | null> {
  return apiFetch<FederationBenchmark>(`/api/federation/benchmark?force=${force}`);
}

// ==================== 浙江电信·医疗数链平台 · AI 病历治理 ====================

export interface DeidEntity {
  start: number;
  end: number;
  masked: string;
}

export interface GovernResult {
  deid: {
    masked_text: string;
    entities: DeidEntity[];
    entity_count: number;
  };
  structured: {
    extractor: string;
    patient: { age: number | null; sex: string | null };
    chief_complaint: string | null;
    diagnoses: string[];
    vitals: { bp: string | null; heart_rate: number | null; temperature: number | null };
    medications: Array<{ name: string; dose: string }>;
    history: string[];
  };
  pipeline: string[];
  compliance: string;
}

/** 病历治理流水线：PHI脱敏 + 结构化（本地LLM优先，规则兜底） */
export async function governNote(text: string, useLlm = true): Promise<GovernResult | null> {
  return apiFetch<GovernResult>("/api/governance/govern", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text, use_llm: useLlm }),
  });
}

// ==================== 浙江电信·医疗数链平台 · 数据要素市场 ====================

export interface DataProductItem {
  id: string;
  name: string;
  provider: string;
  data_type: string;
  description: string;
  sample_count: number;
  price: number;
  price_unit: string;
  privacy_tech: string;
  status: string;
}

export interface DataTransactionItem {
  id: string;
  product_name: string;
  buyer: string;
  amount: number;
  status: string;
  revenue: { provider: number; platform: number; contributor: number };
  purpose: string;
  prev_hash: string | null;
  event_hash: string | null;
  created_at: string | null;
}

export interface RegulatoryView {
  total_transactions: number;
  total_amount: number;
  revenue: { provider: number; platform: number; contributor: number };
  product_count: number;
  products_by_type: Record<string, number>;
  recent_transactions: DataTransactionItem[];
  compliance: { privacy_incidents: number; chain_verified: boolean; note: string };
}

export async function listDataProducts(): Promise<DataProductItem[] | null> {
  return apiFetch<DataProductItem[]>("/api/marketplace/products");
}

export async function purchaseDataProduct(params: {
  product_id: string;
  buyer: string;
  purpose: string;
}): Promise<DataTransactionItem | null> {
  return apiFetch<DataTransactionItem>("/api/marketplace/purchase", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(params),
  });
}

export async function listDataTransactions(limit = 20): Promise<DataTransactionItem[] | null> {
  return apiFetch<DataTransactionItem[]>(`/api/marketplace/transactions?limit=${limit}`);
}

export async function getRegulatoryView(): Promise<RegulatoryView | null> {
  return apiFetch<RegulatoryView>("/api/marketplace/regulatory");
}

// ==================== 支付宝在线支付（Agent 微支付 / 数据产品结算） ====================

export interface PaymentOrderView {
  order_no: string;
  kind: string;
  ref_id: string;
  subject: string;
  amount_cents: number;
  status: string;
  gateway: string;
  trade_no: string | null;
  pay_proof: string | null;
  paid_at: string | null;
  created_at: string | null;
  qr_code?: string;
  /** live 电脑网站支付：支付宝收银台表单 HTML（新窗口写入并自动提交） */
  pay_form?: string | null;
}

/** 支付下单（沙箱返回模拟二维码载荷；live 返回支付宝收银台表单） */
export async function precreatePayment(params: {
  kind: "marketplace" | "agent_service";
  ref_id: string;
  user_id?: string;
}): Promise<PaymentOrderView | null> {
  return apiFetch<PaymentOrderView>("/api/payments/precreate", {
    method: "POST",
    body: JSON.stringify(params),
  });
}

/** 订单状态轮询（扫码页用；无鉴权，仅含金额与状态） */
export async function getPaymentOrder(orderNo: string): Promise<PaymentOrderView | null> {
  return apiFetch<PaymentOrderView>(`/api/payments/order/${encodeURIComponent(orderNo)}`);
}

/** 沙箱模拟扫码支付成功（仅沙箱模式开放） */
export async function completeSandboxPayment(orderNo: string): Promise<{
  order_no: string;
  status: string;
  already: boolean;
  pay_proof?: string;
  settle?: {
    transaction_id: string;
    event_hash: string | null;
    revenue: { provider: number; platform: number; contributor: number };
  } | null;
} | null> {
  return apiFetch("/api/payments/sandbox/complete", {
    method: "POST",
    body: JSON.stringify({ order_no: orderNo }),
  });
}

// ==================== 泛癌卫士（Oncoformer 泛癌预测） ====================

import type {
  CancerReport,
  CancerStatus,
  CancerCohortPatient,
  CancerCohortDetail,
} from "@/lib/mock-data";
import {
  mockCancerStatus,
  mockCancerReport,
  mockCancerCohort,
  mockCancerCohortDetail,
} from "@/lib/mock-data";

/** 泛癌卫士服务形态（真模型 oncoformer / 预计算 precomputed） */
export async function getCancerStatus(): Promise<CancerStatus | null> {
  const data = await apiFetch<CancerStatus>("/api/cancer/status");
  return data ?? mockCancerStatus;
}

/** 对当前用户做泛癌风险预测（真模型不可用时后端返回队列基线） */
export async function predictCancer(userId: string): Promise<CancerReport | null> {
  const data = await apiFetch<CancerReport>(`/api/cancer/${userId}/predict`, {
    method: "POST",
    body: JSON.stringify({ mode: "ehr_only" }),
  });
  return data ?? { ...mockCancerReport, record_id: 0 };
}

/** 泛癌预测历史 */
export async function getCancerHistory(userId: string, limit = 10) {
  const data = await apiFetch<Array<Record<string, unknown>>>(
    `/api/cancer/records/${userId}?limit=${limit}`,
  );
  return data ?? [];
}

/** COMPASS 示例队列列表（每个模式只含 top3 风险预览） */
export async function getCancerCohort(): Promise<{
  patients: CancerCohortPatient[];
  population: CancerStatus["population"];
} | null> {
  const data = await apiFetch<{
    patients: CancerCohortPatient[];
    population: CancerStatus["population"];
  }>("/api/cancer/cohort/patients");
  return data ?? mockCancerCohort;
}

/** 队列患者多模态预测详情（本地真模型实时 / 云端预计算） */
export async function predictCohortPatient(
  pid: string,
  modes = "fused,ehr_only,img_only",
): Promise<CancerCohortDetail | null> {
  const data = await apiFetch<CancerCohortDetail>(
    `/api/cancer/cohort/${encodeURIComponent(pid)}/predict?modes=${encodeURIComponent(modes)}`,
    { method: "POST" },
  );
  return data ?? { ...mockCancerCohortDetail, pid };
}

// ==================== CDM 本体层（P0-1/P0-3） ====================

export interface OntologyObject {
  key: string;
  label: string;
  kind: string;
  description: string;
  primary_tables: string[];
  count: number;
}

export interface OntologyAttribute {
  name: string;
  label: string;
  dtype: string;
  description: string;
  source: string;
  /** 训练契约五元组（WP1/WP4）：T0 筛查前 / T1 检测时 / T2 筛查后 */
  time_point?: string;
  role?: "feature" | "label" | "neither" | string;
  unit?: string;
  value_domain?: string;
  term?: string;
  /** 版本化元数据（WP5）：since 引入版本 / deprecated_at 废弃版本 / replaced_by 替代属性 */
  since?: string;
  deprecated_at?: string;
  replaced_by?: string;
}

export interface OntologyRelation {
  key: string;
  source?: string;
  target?: string;
  label: string;
  cardinality: string;
  soft?: boolean;
  resolver_type?: "fk" | "soft" | "dynamic" | string;
  dynamic?: boolean;
}

export interface OntologyGraphNode {
  id: string;
  object: string;
  object_label: string;
  ref: string;
  label: string;
  summary: string;
  date: string;
}

export interface OntologyGraphEdge {
  source: string;
  target: string;
  relation: string;
}

export interface OntologyPatientGraph {
  patient?: { id: string; name: string; patient_id: number };
  nodes: OntologyGraphNode[];
  edges: OntologyGraphEdge[];
  counts: Record<string, number>;
  relations_used: string[];
}

export interface OntologyMapping {
  table: string;
  object: string | null;
  kind: string;
  note: string;
}

export interface PropagationRule {
  event_type: string;
  source_object: string;
  label: string;
  description: string;
  /** 传播所沿的 CDM 关系边 key（WP3） */
  relations?: string[];
  /** 规则可产生的动作 key（⊆ ACTIONS，WP3） */
  actions?: string[];
}

export interface PropagationAffected {
  object: string;
  ref: string;
  action: string;
  note: string;
  applied: boolean;
}

export interface PropagationEventDetail {
  id: string;
  event_type: string;
  source_object: string;
  payload: Record<string, unknown>;
  affected: PropagationAffected[];
  affected_count: number;
  status: string;
  prev_hash: string;
  event_hash: string;
  created_at: string;
}

/** CDM 对象目录（含行数统计） */
export async function getOntologyObjects(): Promise<{
  objects: OntologyObject[];
  relation_count: number;
} | null> {
  return apiFetch("/api/ontology/objects");
}

/** CDM 对象详情（统一属性 + 关系边） */
export async function getOntologyObjectDetail(key: string): Promise<{
  key: string;
  label: string;
  description: string;
  kind: string;
  primary_tables: string[];
  attributes: OntologyAttribute[];
  relations_out: OntologyRelation[];
  relations_in: OntologyRelation[];
} | null> {
  return apiFetch(`/api/ontology/objects/${encodeURIComponent(key)}`);
}

/** 物理表 → CDM 映射注册表 */
export async function getOntologyMappings(): Promise<{
  mappings: OntologyMapping[];
  external_sources: Record<string, string>;
  validation: Record<string, string[]>;
} | null> {
  return apiFetch("/api/ontology/mappings");
}

/** 患者跨域关联图谱 */
export async function getOntologyPatientGraph(userId: string | number): Promise<OntologyPatientGraph | null> {
  return apiFetch(`/api/ontology/patients/${encodeURIComponent(userId)}/graph`);
}

/** 传播规则目录 */
export async function getPropagationRules(): Promise<PropagationRule[] | null> {
  return apiFetch("/api/ontology/propagation/rules");
}

/** 执行变更传播 */
export async function executePropagation(
  event_type: string,
  source_ref: string,
  payload: Record<string, unknown> = {},
): Promise<PropagationEventDetail | null> {
  return apiFetch("/api/ontology/propagation/events", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ event_type, source_ref, payload }),
  });
}

/** 最近传播事件列表 */
export async function listPropagationEvents(limit = 20): Promise<PropagationEventDetail[] | null> {
  return apiFetch(`/api/ontology/propagation/events?limit=${limit}`);
}

// ==================== 本体升级（WP1–WP5 · Spec §4） ====================

export interface OntologyMeta {
  schema_version: string;
  fingerprint: string;
  counts: { objects: number; attributes: number; relations: number };
  changelog: { version: string; date: string; notes: string }[];
}

export interface TrainingTask {
  key: string;
  title: string;
  feature_time_points: string[];
  label_types: string[];
  exclude_features: string[];
}

export interface TrainingFeatureSchemaItem {
  name: string;
  time_point: string;
  role: string;
  unit: string;
  value_domain: string;
  term: string;
}

/** 训练集聚合预览（后端保证不返回行级数据/标签明文） */
export interface TrainingPreview {
  task: string;
  title: string;
  ontology_version: string;
  feature_contract_hash: string;
  n_ads_rows: number;
  n_rows: number;
  n_features: number;
  n_certified_labels: number;
  label_status_counts: Record<string, number>;
  label_gap: string;
  feature_schema: TrainingFeatureSchemaItem[];
  excluded_t2_columns: string[];
  leakage_check: string;
}

export interface TrainingManifest {
  id: number;
  task: string;
  ontology_version: string;
  feature_contract_hash: string;
  dataset_version: string;
  n_rows: number;
  n_features: number;
  n_certified_labels: number;
  feature_schema: TrainingFeatureSchemaItem[];
  created_by: string;
  created_at: string;
}

/** 邻接/居民图统一响应（WP2）：supported=false 仅表示未实现 */
export interface OntologyNeighbors {
  object?: string;
  ref?: string;
  supported: boolean;
  reason: string;
  notes: string[];
  nodes: OntologyGraphNode[];
  edges: OntologyGraphEdge[];
  counts: Record<string, number>;
  relations_used: string[];
}

export interface TerminologySearchItem {
  id: number;
  system: string;
  code: string;
  display: string;
  definition: string;
  synonyms: string[];
}

export interface TerminologyConceptBrief {
  id: number;
  system: string;
  code: string;
  display: string;
}

export interface TerminologyConceptDetail {
  id: number;
  system: string;
  code: string;
  display: string;
  definition: string;
  effective_time: string | null;
  obsolete_time: string | null;
  synonyms: { synonym: string; lang: string; type: string }[];
  relationships_out: { relationship_id: string; target: TerminologyConceptBrief }[];
  relationships_in: { relationship_id: string; source: TerminologyConceptBrief }[];
  maps_out: { map_type: string; target: TerminologyConceptBrief }[];
  maps_in: { map_type: string; source: TerminologyConceptBrief }[];
}

export interface TerminologyMapRow {
  map_type: string;
  source: TerminologyConceptBrief;
  target: TerminologyConceptBrief;
}

export interface TerminologySeedStats {
  created: number;
  skipped: number;
  synonyms_created: number;
  synonyms_skipped: number;
  relationships_created: number;
  relationships_skipped: number;
  maps_created: number;
  maps_skipped: number;
}

export interface PropagationAction {
  key: string;
  label: string;
  description: string;
  requires_review: boolean;
}

export interface ChainVerifyReport {
  valid: boolean;
  count: number;
  broken_at: string | null;
}

/** 本体元信息（版本/指纹/计数/changelog） */
export async function getOntologyMeta(): Promise<OntologyMeta | null> {
  return apiFetch("/api/ontology/meta");
}

/** 训练任务注册表（3 个任务） */
export async function getTrainingTasks(): Promise<{ ontology_version: string; tasks: TrainingTask[] } | null> {
  return apiFetch("/api/ontology/training/tasks");
}

/** 训练集聚合预览（聚合与 schema，无行级数据） */
export async function getTrainingPreview(task: string): Promise<TrainingPreview | null> {
  return apiFetch(`/api/ontology/training/tasks/${encodeURIComponent(task)}/preview`);
}

/** 创建训练数据集构建清单（写操作限四角色，created_by 取登录身份） */
export async function createTrainingManifest(
  task: string,
  datasetVersion?: string,
): Promise<TrainingManifest | null> {
  return apiFetch("/api/ontology/training/manifests", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ task, dataset_version: datasetVersion || null }),
  });
}

/** 训练清单列表（读同样限四角色） */
export async function listTrainingManifests(task?: string, limit = 20): Promise<{ items: TrainingManifest[] } | null> {
  const q = new URLSearchParams({ limit: String(limit) });
  if (task) q.set("task", task);
  return apiFetch(`/api/ontology/training/manifests?${q.toString()}`);
}

/** 任意对象邻接查询（supported=false 仅表示未实现，禁止 !supported 判断） */
export async function getOntologyNeighbors(objectKey: string, ref: string): Promise<OntologyNeighbors | null> {
  return apiFetch(`/api/ontology/objects/${encodeURIComponent(objectKey)}/neighbors/${encodeURIComponent(ref)}`);
}

/** HPCV 居民专病链图（doctor/regulator/hospital_admin；字段最小化） */
export async function getOntologyResidentGraph(residentId: string): Promise<OntologyNeighbors | null> {
  return apiFetch(`/api/ontology/residents/${encodeURIComponent(residentId)}/graph`);
}

/** 居民专病链图（带状态码：403 未授权 / 429 限流 / 404 不存在分别提示） */
export async function getOntologyResidentGraphWithStatus(
  residentId: string,
): Promise<{ status: number; data: OntologyNeighbors | null; detail: string }> {
  return apiFetchWithStatus(`/api/ontology/residents/${encodeURIComponent(residentId)}/graph`);
}

/** 术语搜索（规范名/编码/同义词子串，大小写不敏感） */
export async function searchTerminology(
  q: string,
  system?: string,
  limit = 20,
): Promise<{ total: number; items: TerminologySearchItem[] } | null> {
  const params = new URLSearchParams({ q, limit: String(limit) });
  if (system) params.set("system", system);
  return apiFetch(`/api/ontology/terminology/search?${params.toString()}`);
}

/** 术语概念详情（同义词/出/入关系/出/入映射） */
export async function getTerminologyConcept(conceptId: number): Promise<TerminologyConceptDetail | null> {
  return apiFetch(`/api/ontology/terminology/concepts/${conceptId}`);
}

/** 术语映射查询（source/target 可选 SYSTEM:CODE 过滤） */
export async function getTerminologyMaps(source?: string, target?: string): Promise<{ items: TerminologyMapRow[] } | null> {
  const params = new URLSearchParams();
  if (source) params.set("source", source);
  if (target) params.set("target", target);
  const qs = params.toString();
  return apiFetch(`/api/ontology/terminology/maps${qs ? `?${qs}` : ""}`);
}

/** 重载术语种子（operator/regulator；幂等，返回统计） */
export async function reseedTerminology(): Promise<TerminologySeedStats | null> {
  return apiFetch("/api/ontology/terminology/seed", { method: "POST" });
}

/** 传播动作目录（update/flag_review/notify） */
export async function getPropagationActions(): Promise<{ actions: PropagationAction[] } | null> {
  return apiFetch("/api/ontology/actions");
}

/** 存证链连续性校验报告 */
export async function verifyPropagationEvents(): Promise<ChainVerifyReport | null> {
  return apiFetch("/api/ontology/propagation/events/verify");
}

/** Ask-数链：LLM 经本体语义查询（返回含 ontology_trace 可解释面板） */
export async function askDataChain(question: string): Promise<{
  answer_summary: string;
  query: { natural_language: string; sql: string | null; row_count: number; source: string };
  result_table: { columns: string[]; rows: unknown[][]; row_count: number };
  ontology_trace: {
    matched: string | null;
    label?: string;
    mode: string;
    objects: string[];
    object_labels?: string[];
    relations: string[];
    backend: string | null;
    explain: string;
    router?: {
      label: string | null;
      prob: number | null;
      margin: number | null;
      probs: Record<string, number>;
      skip_llm: boolean;
    };
    params?: Record<string, string>;
  };
  ontology_detail?: unknown;
} | null> {
  return apiFetch("/api/data/query", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  });
}

// ==================== Solution Exchange 质保应用（P1-1/P1-2/P1-3） ====================

export interface ExchangeQaResult {
  rule: string;
  passed: boolean;
  detail: string;
}

export interface ExchangeApplicationItem {
  id: string;
  app_name: string;
  provider: string;
  version: string;
  self_built: boolean;
  manifest: Record<string, unknown>;
  qa_results: ExchangeQaResult[];
  certificate_hash: string;
  status: string;
  reviewer_note: string;
  product_id: string;
  prev_hash: string;
  event_hash: string;
  created_at: string;
  reviewed_at: string | null;
}

export interface ExchangeStats {
  app_id: string;
  adoption_count: number;
  adopting_hospitals: string[];
  total_calls: number;
  rating_count: number;
  avg_rating: number | null;
  recent: Array<{ hospital: string; event: string; score: number | null; created_at: string }>;
}

/** 提交应用上架申请（自动质量门四规则） */
export async function applyExchange(body: {
  app_name: string;
  provider: string;
  self_built?: boolean;
  manifest: Record<string, unknown>;
}): Promise<ExchangeApplicationItem | null> {
  return apiFetch("/api/exchange/apply", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

/** 应用申请列表（可按状态过滤） */
export async function listExchangeApplications(status?: string): Promise<ExchangeApplicationItem[] | null> {
  const q = status ? `?status=${encodeURIComponent(status)}` : "";
  return apiFetch(`/api/exchange/applications${q}`);
}

/** 跨院采用统计 */
export async function getExchangeStats(appId: string): Promise<ExchangeStats | null> {
  return apiFetch(`/api/exchange/applications/${encodeURIComponent(appId)}/stats`);
}

/** 记录医院采用 */
export async function adoptExchangeApp(appId: string, hospital: string): Promise<boolean> {
  return apiFetch(`/api/exchange/applications/${encodeURIComponent(appId)}/adopt`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ hospital }),
  }) !== null;
}

/** 记录一次调用 */
export async function callExchangeApp(appId: string, hospital: string): Promise<boolean> {
  return apiFetch(`/api/exchange/applications/${encodeURIComponent(appId)}/call`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ hospital }),
  }) !== null;
}

/** 临床有用性评分（1-5） */
export async function rateExchangeApp(appId: string, hospital: string, score: number): Promise<boolean> {
  return apiFetch(`/api/exchange/applications/${encodeURIComponent(appId)}/rate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ hospital, score }),
  }) !== null;
}

// ==================== 回写分级与标杆场景（P2-1/P2-2） ====================

export interface WritebackLevel {
  agent: string;
  label: string;
  level: "L1" | "L2" | "L3";
  evidence: string;
  writeback: string;
}

export interface LighthouseKpi {
  key: string;
  label: string;
  value: number | string;
  unit: string;
  caliber: string;
  caveat: string;
}

export interface LighthouseScenario {
  key: string;
  name: string;
  counterpart: string;
  who_uses: string;
  process_change: string;
  writeback: string;
  kpis: LighthouseKpi[];
}

/** 智能体回写分级（回写三深浅 · 治理成熟度） */
export async function getWritebackLevels(): Promise<{
  levels: Record<string, string>;
  agents: WritebackLevel[];
  summary: Record<string, number>;
} | null> {
  return apiFetch("/api/ontology/writeback-levels");
}

/** 标杆场景 KPI 看板（三场景四段式） */
export async function getLighthouse(): Promise<{
  scenarios: LighthouseScenario[];
  caveat: string;
  template: string;
} | null> {
  return apiFetch("/api/ontology/lighthouse");
}

// ==================== 证据透明（P3-2） ====================

export interface EvidenceItem {
  key: string;
  name: string;
  value: number | string;
  unit?: string;
  caliber: string;
  sample: string;
  limitations: string;
  source: string;
  reproducible: boolean;
}

/** 证据透明报告（全部对外 KPI 的口径/样本/局限/版本，公开可查） */
export async function getEvidenceReport(): Promise<{
  version: string;
  updated_at: string;
  principles: string[];
  items: EvidenceItem[];
} | null> {
  return apiFetch("/api/evidence");
}

// ==================== Agent 分层决策：置信度分流 + 可演化治理规则（P1/P2） ====================

export type TriageStatus = "auto" | "pending" | "approved" | "rejected";

/** 分流台账条目：一条智能体结论（只含内部用户标识，不含姓名/原文） */
export interface TriageItem {
  id: string;
  source: string; // cancer / health_alert
  subject_ref: string; // 内部用户标识；人群级结论为空
  hospital_id: number | null;
  conclusion_key: string;
  conclusion: string;
  confidence: number;
  threshold: number;
  basis: string; // presence / pattern / absence / model / population_baseline
  basis_label: string;
  reason: string;
  status: TriageStatus;
  occurrences: number;
  created_at: string | null;
  last_seen_at: string | null;
  reviewer_id: string;
  review_note: string;
  reviewed_at: string | null;
  review_prev_hash: string | null;
  review_hash: string | null;
}

export interface TriageQueueResponse {
  total: number;
  status: string;
  scope_hospital_id: number | null;
  items: TriageItem[];
}

export interface TriageStats {
  total: number;
  by_status: Record<string, number>;
  by_source: Record<string, number>;
  by_basis: Record<string, number>;
  auto_rate: number | null;
  threshold: number;
  review_events: number;
  chain_valid: boolean;
  caliber: string;
}

interface GoldenScore {
  cases: number;
  correct: number;
  accuracy: number;
  false_accept: number;
  false_accept_cases: string[];
  missed_cases: string[];
}

/** 规则回放报告：golden（金标指标，放行门）+ history（存量数据翻转预览） */
export interface RuleReplayReport {
  rule_key: string;
  replayed_at: string;
  baseline_params: Record<string, unknown>;
  proposed_params: Record<string, unknown>;
  golden?: { version?: number; baseline?: GoldenScore; proposed?: GoldenScore; error?: string; detail?: string };
  history: Record<string, unknown>;
  checks: Array<{ name: string; ok: boolean; baseline?: number; proposed?: number }>;
  degraded: boolean;
}

export type RuleStatus = "proposed" | "active" | "retired" | "rejected";

export interface GovernanceRuleItem {
  id: string;
  rule_key: string;
  label: string;
  module: string;
  stage: string;
  action: string;
  params: Record<string, unknown>;
  version: number;
  status: RuleStatus;
  note: string;
  source: string;
  replay_report: RuleReplayReport;
  proposed_by: string;
  prev_hash: string | null;
  event_hash: string | null;
  created_at: string | null;
  activated_at: string | null;
  retired_at: string | null;
}

export interface RuleCatalogItem {
  key: string;
  label: string;
  module: string;
  stage: string;
  action: string;
  description: string;
  default: Record<string, unknown>;
  effective: Record<string, unknown>;
  source: "default" | "rule"; // default = 规则表无 active 版本，回落代码默认值
  version: number | null;
  rule_id: string | null;
  active_since: string | null;
}

export interface RuleCatalog {
  rules: RuleCatalogItem[];
  golden_version: number | null;
  note: string;
}

/** 治理面板注入的请求结果：带状态码与解析后的响应体（4xx 的 detail 需要展示） */
export interface GovernanceCallResult {
  ok: boolean;
  status: number;
  body: unknown;
}

export type GovernanceCall = (path: string, init?: RequestInit) => Promise<GovernanceCallResult>;

// ===========================================================================
// HPCV-GV1.0 专病数据集（幽门螺杆菌队列 · 一主五源、三层六门、双标一裁）
// ===========================================================================

export interface HpcvSource {
  key: string;
  label: string;
  dialect: string;
  person_key: string;
  frequency: string;
  file: string;
}

export interface HpcvGateResult {
  gate: string;
  item: string;
  value: string;
  threshold: string;
  passed: boolean;
}

export interface HpcvGateRun {
  id: string;
  batch_id: string;
  results: HpcvGateResult[];
  passed_count: number;
  total_count: number;
  metrics: Record<string, string>;
  certificate_hash: string;
  prev_hash: string;
  event_hash: string;
  created_at: string;
  all_passed: boolean;
}

export interface HpcvOverview {
  dataset_version: string;
  batch_id: string;
  residents: number;
  visits: number;
  valid_persons: number;
  valid_person_rate: number | null;
  endoscopies: number;
  labels: { total: number; double_annotated: number; disagree: number; by_class: Record<string, number> };
  merge: { auto_merged: number; pending: number };
  s_distribution: Record<string, number>;
  e_distribution: Record<string, number>;
  gate: HpcvGateRun | null;
  triage_review: Record<string, number>;
  caliber: string;
}

export interface HpcvCohortItem {
  resident_id: string;
  age_group: string;
  gender: string;
  community_code: string;
  infection_state: string;
  endoscopy_class: string;
  severity_grade: string;
  push_level: string;
  valid_person: string;
  dataset_version: string;
}

/** 五源 schema 全景（方言/人员键/频率） */
export async function getHpcvSources(): Promise<{ dataset_version: string; sources: HpcvSource[] } | null> {
  return apiFetch("/api/hpcv/sources");
}

/** 队列概况（计数/分布/门禁摘要/分流统计） */
export async function getHpcvOverview(): Promise<HpcvOverview | null> {
  return apiFetch("/api/hpcv/overview");
}

/** 重跑全链路（五源 CSV → 加工 → 落库 → 门禁 → 证书） */
export async function runHpcvPipeline(): Promise<{ counts: Record<string, number>; gate_run: HpcvGateRun; triage: { drafts: number; pending: number } } | null> {
  return apiFetch("/api/hpcv/pipeline/run", { method: "POST" });
}

/** 最新门禁结果 */
export async function getHpcvGates(): Promise<HpcvGateRun | null> {
  return apiFetch("/api/hpcv/gates");
}

export interface HpcvRealCaliber {
  dataset_version: string;
  sample_size: number;
  structure: string;
  dictionary_version: string;
  dictionary_note: string;
  double_annotation: {
    n_filled: number; n_total: number; agree_rate: number; kappa: number;
    threshold: number; passed: boolean; disagree: number; arbitrated: number;
    closed: boolean; note: string;
  };
  gates: { total: number; passed: number; confirmed_limitations: number; failed: number; note: string };
  valid_persons: { count: number; total: number; note: string };
  s_distribution: Record<string, number>;
  endoscopy: { gastro_pending: number; colon: number; status: string };
  serum_cutoff: { actual: number; deprecated_dict: number; unit: string };
  sources: string[];
  updated_at: string;
  disclaimer: string;
}

/** 真实课题样例口径（医院真实数据 GV1.0-S2000V2.1，非平台模拟；经 12/15 独立核验） */
export async function getHpcvRealCaliber(): Promise<HpcvRealCaliber | null> {
  return apiFetch("/api/hpcv/real-caliber");
}

/** 主索引合并日志 */
export async function getHpcvMergeLog(): Promise<{ id: number; rule: string; confidence: number; from_key: string; to_resident: string; action: string }[] | null> {
  return apiFetch("/api/hpcv/merge-log");
}

/** 一人一档（分页） */
export async function getHpcvCohort(page = 1, pageSize = 50, state = ""): Promise<{ total: number; items: HpcvCohortItem[] } | null> {
  const q = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
  if (state) q.set("state", state);
  return apiFetch(`/api/hpcv/cohort?${q}`);
}

/** 队列标注（可按分层/分歧过滤） */
export async function getHpcvLabels(params: { label_class?: string; disagree?: boolean } = {}): Promise<{ label_id: string; resident_id: string; label_type: string; label_value: string; label_class: string; disagree: boolean; arbitrate_result: string; annotator_1: string; annotator_2: string }[] | null> {
  const q = new URLSearchParams();
  if (params.label_class) q.set("label_class", params.label_class);
  if (params.disagree !== undefined) q.set("disagree", String(params.disagree));
  const qs = q.toString();
  return apiFetch(`/api/hpcv/labels${qs ? `?${qs}` : ""}`);
}

/** 仲裁（双标一裁终态）：复核 triage 结论并回写标注 */
export async function arbitrateHpcvLabel(labelId: string, body: { action: string; final_value?: string; note?: string; reviewer_id?: string }): Promise<{ label: { label_id: string; label_value: string; arbitrate_result: string }; review: { status: string } } | null> {
  return apiFetch(`/api/hpcv/labels/${labelId}/arbitrate`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

/** 授权撤回（15 日生效语义，cohort.consent_withdrawn 事件） */
export async function withdrawHpcvConsent(consentId: number, note = ""): Promise<{ consent: { granted: boolean }; event: { event_type: string } } | null> {
  return apiFetch(`/api/hpcv/consents/${consentId}/withdraw?note=${encodeURIComponent(note)}`, { method: "POST" });
}

/** k≥10 匿名导出 */
export async function exportHpcvCohort(minK = 10): Promise<{ rows: Record<string, unknown>[]; suppressed_groups: string[]; group_counts: Record<string, number>; min_k: number } | null> {
  return apiFetch(`/api/hpcv/cohort/export?min_k=${minK}`);
}

/** 泛癌卫士 · HPCV 队列胃癌风险分层汇总 */
export async function getHpcvRiskSummary(): Promise<{ total: number; by_level: Record<string, number>; high_risk: { resident_id: string; score: number; level: string; factors: { factor: string; points: number }[] }[]; engine: string; source: string } | null> {
  return apiFetch("/api/cancer/hpcv/summary");
}

/** 单人胃癌风险评估（高风险自动进 triage 医师在环） */
export async function assessHpcvResident(residentId: string): Promise<{ resident_id: string; score: string | number; level: string; factors: { factor: string; points: number }[]; engine: string; source: string; confidence: number; triage_status?: string } | null> {
  return apiFetch(`/api/cancer/hpcv/${residentId}/assess`, { method: "POST" });
}

// ==================== 医疗知识库（/knowledge 页面） ====================

/** 知识库单条证据（含引用格式与 doc_id/chunk_id 定位，供回读原文） */
export interface KbReference {
  title: string;
  category: string;
  publish_date: string;
  source: string;
  score: number;
  citation: string;
  doc_id: string;
  chunk_id: string;
  content: string;
}

/** 知识库统计（/api/kb/stats） */
export interface KbStats {
  available: boolean;
  status?: string;
  total_chunks: number;
  total_documents: number;
  categories: string[];
  category_count: number;
  disclaimer: string;
}

/** 知识库检索响应（/api/kb/search） */
export interface KbSearchResponse {
  query: string;
  mode: "fast" | "slow";
  total: number;
  degraded: boolean;
  hops: number;
  judged: number;
  not_covered: boolean;
  disclaimer: string;
  results: KbReference[];
}

/** 知识库政策参谋问答响应（/api/kb/ask） */
export interface KbAskResponse {
  query: string;
  response: string;
  disclaimer: string;
  data: {
    matched_count?: number;
    sources?: string[];
    citations?: string[];
    references?: KbReference[];
    top_policy?: string;
    scores?: number[];
    not_covered?: boolean;
    degraded?: boolean;
    agent_trace?: {
      steps?: string[];
      hops?: number;
      originals_read?: number;
      evidence_count?: number;
    };
  };
  evidence?: Array<{ type?: string; title?: string; source?: string; citation?: string; score?: number }>;
}

/** 政策原文整篇（/api/kb/doc/{doc_id}） */
export interface KbOriginalDoc {
  doc_id: string;
  title: string;
  category?: string;
  source?: string;
  publish_date?: string;
  effective_date?: string;
  expire_date?: string;
  content: string;
  disclaimer?: string;
}

/** 获取医疗知识库统计（知识库未初始化时返回 available=false 的对象，不返回 null） */
export async function getKbStats(): Promise<KbStats | null> {
  return apiFetch<KbStats>("/api/kb/stats");
}

/** 知识库证据检索：mode=fast 快路三路 RRF；mode=slow 慢路决策模型判证据 + 多跳 */
export async function searchKb(
  query: string,
  options: { mode?: "fast" | "slow"; category?: string; top_k?: number } = {},
): Promise<KbSearchResponse | null> {
  const { mode = "fast", category, top_k = 6 } = options;
  return apiFetch<KbSearchResponse>("/api/kb/search", {
    method: "POST",
    body: JSON.stringify({ query, mode, category: category || null, top_k }),
  });
}

/** 政策参谋 Agent 问答（慢路判证据 → 回读原文 → 引用 + 免责声明）；慢路 P95 约 7s，超时放宽 */
export async function askKb(query: string): Promise<KbAskResponse | null> {
  return apiFetch<KbAskResponse>("/api/kb/ask", {
    method: "POST",
    body: JSON.stringify({ query }),
    signal: AbortSignal.timeout(60000),
  });
}

/** 回读政策原文整篇 */
export async function getKbDoc(docId: string): Promise<KbOriginalDoc | null> {
  return apiFetch<KbOriginalDoc>(`/api/kb/doc/${encodeURIComponent(docId)}`);
}
