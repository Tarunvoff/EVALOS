export const API_BASE =
  process.env.NEXT_PUBLIC_EVALOS_API_BASE || "http://localhost:8000";

export type TraceSummary = {
  request_id: string;
  model: string;
  provider: string;
  domain: string | null;
  query: string;
  start_ts: number;
  latency_ms: number | null;
  outcome: string | null;
  quality_score: number | null;
  repairs: number;
  rollback_count: number;
  grounding_score: number | null;
  hallucination_rate: number | null;
  total_tokens: number;
};

export type DashboardMetrics = {
  benchmark_summary: { run_id: string; result_count: number } | null;
  last_trace: Record<string, unknown> | null;
  trace_count: number;
  avg_quality_score: number | null;
  total_repairs: number;
  total_rollbacks: number;
  recent_traces: TraceSummary[];
  model_breakdown: Array<{
    model: string;
    requests: number;
    avg_quality: number | null;
    repairs: number;
  }>;
  last_benchmark_results: Array<Record<string, unknown>>;
};

export async function fetchDashboardMetrics(): Promise<DashboardMetrics | null> {
  try {
    const res = await fetch(`${API_BASE}/dashboard/metrics`, {
      cache: "no-store",
    });
    if (!res.ok) return null;
    return (await res.json()) as DashboardMetrics;
  } catch {
    return null;
  }
}

export async function fetchTraces(limit = 30): Promise<TraceSummary[]> {
  try {
    const res = await fetch(`${API_BASE}/traces?limit=${limit}`, {
      cache: "no-store",
    });
    if (!res.ok) return [];
    const data = (await res.json()) as { traces?: TraceSummary[] };
    return data.traces ?? [];
  } catch {
    return [];
  }
}

export async function fetchTraceDetail(
  requestId: string
): Promise<Record<string, unknown> | null> {
  try {
    const res = await fetch(`${API_BASE}/traces/${encodeURIComponent(requestId)}`, {
      cache: "no-store",
    });
    if (!res.ok) return null;
    const data = (await res.json()) as { trace?: Record<string, unknown> };
    return data.trace ?? null;
  } catch {
    return null;
  }
}

export function subscribeDashboardStream(
  onTrace: (summary: TraceSummary) => void,
  onStatusChange?: (connected: boolean) => void
): () => void {
  if (typeof window === "undefined" || typeof EventSource === "undefined") {
    return () => {};
  }
  const source = new EventSource(`${API_BASE}/dashboard/stream`);
  source.onopen = () => onStatusChange?.(true);
  source.onerror = () => onStatusChange?.(false);
  source.addEventListener("trace", (event) => {
    try {
      const parsed = JSON.parse((event as MessageEvent).data) as TraceSummary;
      onTrace(parsed);
      onStatusChange?.(true);
    } catch {
      // Ignore malformed SSE payloads
    }
  });
  return () => {
    source.close();
  };
}
