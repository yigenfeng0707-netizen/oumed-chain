"use client";

/**
 * 动态指挥舱数据层：仅请求真实后端聚合接口，失败保留上一帧真实快照并标记离线，
 * 绝不使用 mock 数据兜底或随机数伪造实时数据。
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { API_BASE } from "@/lib/api";
import { getAuthToken } from "@/lib/auth";

export interface ScreenFeedItem {
  kind: string;
  title: string;
  status: string;
  hash: string | null;
  ts: string | null;
}

export interface ScreenObjectNode {
  key: string;
  label: string;
  kind: string;
}

export interface ScreenObjectEdge {
  source: string;
  target: string;
  label: string;
}

export interface ScreenOverview {
  generated_at: string;
  cache_ttl_seconds: number;
  demo_mode: boolean;
  ontology: {
    available: boolean;
    schema_version?: string;
    fingerprint?: string;
    objects?: number;
    attributes?: number;
    relations?: number;
    nodes?: ScreenObjectNode[];
    edges?: ScreenObjectEdge[];
    table_counts?: Record<string, number>;
  };
  governance: {
    available: boolean;
    triage?: {
      total: number;
      by_status: Record<string, number>;
      by_source: Record<string, number>;
      auto_rate: number;
      threshold: number;
    };
    conflicts?: { by_status: Record<string, number> };
    rules?: { by_status: Record<string, number> };
    governed_records?: {
      total: number;
      phi_entities: number;
      by_engine: Record<string, number>;
    };
    access_denials?: { count_401_403: number };
    active_hospitals?: number;
  };
  federation: {
    available: boolean;
    jobs?: {
      total: number;
      by_status: Record<string, number>;
      latest_task: string | null;
      latest_final_auc: number | null;
      latest_done_at: string | null;
      recent: {
        task: string;
        rounds: number;
        dp_sigma: number;
        status: string;
        duration_ms: number | null;
        hash: string | null;
        ts: string | null;
      }[];
    };
    nodes?: { total: number; by_status: Record<string, number> };
    distributed?: { total: number; by_status: Record<string, number> };
  };
  market: {
    available: boolean;
    products?: {
      total: number;
      on_sale: number;
      by_type: Record<string, number>;
    };
    transactions?: {
      total: number;
      total_amount: number;
      completed_amount: number;
      recent: {
        product_name: string;
        buyer: string;
        amount: number;
        status: string;
        hash: string | null;
        ts: string | null;
      }[];
    };
    exchange?: {
      total: number;
      by_status: Record<string, number>;
      recent: {
        app_name: string;
        provider: string;
        status: string;
        self_built: boolean;
        hash: string | null;
        ts: string | null;
      }[];
    };
    adoptions?: { by_event: Record<string, number> };
  };
  hpcv: {
    available: boolean;
    cohort?: {
      residents: number;
      visits: number;
      valid_persons: number;
      endoscopies: number;
      labels_total: number;
      labels_by_status: Record<string, number>;
    };
    latest_gate?: {
      batch_id: string;
      passed: number;
      total: number;
      certificate_hash: string | null;
      ts: string | null;
    } | null;
    real_caliber?: {
      dataset_version?: string;
      sample_size?: number;
      kappa?: number;
      gates?: {
        total?: number;
        passed?: number;
        confirmed_limitations?: number;
        failed?: number;
        note?: string;
      };
      valid_persons?: { count?: number; total?: number; note?: string };
      endoscopy?: { gastro_pending?: number; colon?: number; status?: string };
      s_distribution?: Record<string, number>;
      updated_at?: string;
      disclaimer?: string;
    };
  };
  chains: {
    available: boolean;
    propagation?: { valid: boolean; count: number; broken_at: string | null };
    federation?: { valid: boolean; count: number };
    market?: { valid: boolean; count: number };
    anchors?: {
      total: number;
      by_status: Record<string, number>;
      latest: {
        tip_hash: string | null;
        status: string;
        event_count: number;
        ts: string | null;
      } | null;
    };
  };
  kb: {
    available: boolean;
    total_documents: number;
    total_chunks: number;
    category_count: number;
  };
  llm_available: boolean;
  feed: ScreenFeedItem[];
}

export interface ScreenObjectDetail {
  key: string;
  label: string;
  kind: string;
  description?: string;
  primary_tables?: string[];
  schema_version?: string;
  attributes?: {
    name: string;
    label?: string;
    dtype?: string;
    description?: string;
    source?: string;
    role?: string;
  }[];
  relations_out?: { key: string; target: string; label?: string }[];
  relations_in?: { key: string; source: string; label?: string }[];
}

export async function fetchScreenJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 12000);
  const onOuterAbort = () => controller.abort();
  if (signal) {
    if (signal.aborted) controller.abort();
    else signal.addEventListener("abort", onOuterAbort);
  }
  try {
    const token = getAuthToken();
    const headers: Record<string, string> = { Accept: "application/json" };
    if (token) headers["X-User-Token"] = token;
    const res = await fetch(`${API_BASE}${path}`, {
      headers,
      signal: controller.signal,
      cache: "no-store",
    });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    const ct = res.headers.get("content-type") || "";
    if (!ct.includes("application/json")) {
      throw new Error("响应非 JSON");
    }
    return (await res.json()) as T;
  } finally {
    clearTimeout(timer);
    if (signal) signal.removeEventListener("abort", onOuterAbort);
  }
}

export interface ScreenPollingState<T> {
  data: T | null;
  online: boolean;
  loading: boolean;
  error: string | null;
  lastSuccessAt: Date | null;
  refresh: () => void;
}

/**
 * 轮询真实后端：页面隐藏时暂停，恢复可见立即刷新；失败保留上一帧数据并标离线。
 */
export function useScreenPolling<T>(path: string, intervalMs: number): ScreenPollingState<T> {
  const [data, setData] = useState<T | null>(null);
  const [online, setOnline] = useState(true);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [lastSuccessAt, setLastSuccessAt] = useState<Date | null>(null);
  const [nonce, setNonce] = useState(0);
  const inFlight = useRef<AbortController | null>(null);

  const refresh = useCallback(() => setNonce((n) => n + 1), []);

  useEffect(() => {
    let disposed = false;
    let timer: ReturnType<typeof setTimeout> | null = null;

    const run = async () => {
      if (disposed) return;
      inFlight.current?.abort();
      const controller = new AbortController();
      inFlight.current = controller;
      try {
        const json = await fetchScreenJson<T>(path, controller.signal);
        if (disposed) return;
        setData(json);
        setOnline(true);
        setError(null);
        setLastSuccessAt(new Date());
      } catch (err) {
        if (disposed || controller.signal.aborted) return;
        setOnline(false);
        setError(err instanceof Error ? err.message : "网络异常");
      } finally {
        if (!disposed) {
          setLoading(false);
          timer = setTimeout(run, intervalMs);
        }
      }
    };

    const onVisibility = () => {
      if (document.hidden) {
        if (timer) clearTimeout(timer);
        timer = null;
        inFlight.current?.abort();
      } else if (!disposed) {
        if (timer) clearTimeout(timer);
        void run();
      }
    };

    void run();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      disposed = true;
      if (timer) clearTimeout(timer);
      inFlight.current?.abort();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [path, intervalMs, nonce]);

  return { data, online, loading, error, lastSuccessAt, refresh };
}
