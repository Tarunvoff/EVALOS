"use client";

import { useEffect, useMemo, useState } from "react";
import Shell from "@/components/Shell";
import Panel from "@/components/Panel";
import {
  DashboardMetrics,
  TraceSummary,
  fetchDashboardMetrics,
  subscribeDashboardStream,
} from "@/lib/api";
import {
  Area,
  AreaChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

const fallbackTimeline = [
  { t: "0h", value: 0.72 },
  { t: "2h", value: 0.76 },
  { t: "4h", value: 0.81 },
  { t: "6h", value: 0.86 },
  { t: "8h", value: 0.9 },
  { t: "10h", value: 0.92 },
];

export default function DashboardPage() {
  const [metrics, setMetrics] = useState<DashboardMetrics | null>(null);
  const [liveTraces, setLiveTraces] = useState<TraceSummary[]>([]);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    let active = true;
    fetchDashboardMetrics().then((data) => {
      if (!active || !data) return;
      setMetrics(data);
      setLiveTraces(data.recent_traces || []);
    });

    const unsubscribe = subscribeDashboardStream(
      (trace) => {
        setLiveTraces((prev) => {
          const filtered = prev.filter((t) => t.request_id !== trace.request_id);
          return [trace, ...filtered].slice(0, 20);
        });
        fetchDashboardMetrics().then((data) => {
          if (active && data) setMetrics(data);
        });
      },
      (status) => setConnected(status)
    );

    return () => {
      active = false;
      unsubscribe();
    };
  }, []);

  const chartData = useMemo(() => {
    const scored = [...liveTraces]
      .reverse()
      .filter((t) => t.quality_score !== null);
    if (scored.length === 0) return fallbackTimeline;
    return scored.map((t, idx) => ({
      t: `#${idx + 1}`,
      value: Number((t.quality_score ?? 0).toFixed(3)),
    }));
  }, [liveTraces]);

  const latest = liveTraces[0] ?? null;

  return (
    <Shell
      title="Reliability Dashboard"
      subtitle="Live visibility into system reliability, hallucinations, rollbacks, and selective repairs."
    >
      <div className="mb-4 flex items-center justify-between text-xs">
        <div className="flex items-center gap-2">
          <span
            className={`inline-block h-2.5 w-2.5 rounded-full ${
              connected ? "bg-emerald-400" : "bg-amber-400"
            }`}
          />
          <span className="text-slate-300">
            {connected ? "SSE Stream Connected" : "Preview Mode (Start API for live stream)"}
          </span>
        </div>
        <span className="text-slate-400">
          Recorded traces: {metrics?.trace_count ?? 0}
        </span>
      </div>

      <div className="grid gap-6 lg:grid-cols-[1.2fr_0.8fr]">
        <Panel
          title="System Reliability"
          description="Quality score over time across production runs."
        >
          <div className="h-56 min-w-0">
            <ResponsiveContainer width="100%" height="100%" minWidth={1} minHeight={1}>
              <AreaChart data={chartData}>
                <defs>
                  <linearGradient id="systemReliability" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#2fd4b6" stopOpacity={0.7} />
                    <stop offset="100%" stopColor="#2fd4b6" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <XAxis dataKey="t" tick={{ fill: "#94a3b8", fontSize: 12 }} />
                <YAxis domain={[0, 1]} tick={{ fill: "#94a3b8", fontSize: 12 }} />
                <Tooltip
                  contentStyle={{
                    background: "rgba(10, 15, 25, 0.9)",
                    border: "1px solid rgba(255,255,255,0.1)",
                    borderRadius: 12,
                    color: "#e2e8f0",
                    fontSize: 12,
                  }}
                />
                <Area
                  type="monotone"
                  dataKey="value"
                  stroke="#2fd4b6"
                  fill="url(#systemReliability)"
                  strokeWidth={2}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </Panel>
        <Panel
          title="Live Trace Monitor"
          description="Streaming trace metadata from the last request."
        >
          <div className="space-y-3 text-sm text-slate-300">
            <div className="rounded-xl border border-white/10 bg-white/5 p-3">
              Model: {latest ? latest.model : "llama3:latest (preview)"}
            </div>
            <div className="rounded-xl border border-white/10 bg-white/5 p-3">
              Repair attempts: {latest ? latest.repairs : 0}
            </div>
            <div className="rounded-xl border border-white/10 bg-white/5 p-3">
              Rollbacks: {latest ? latest.rollback_count : 0}
            </div>
            <div className="rounded-xl border border-white/10 bg-white/5 p-3">
              Grounding score:{" "}
              {latest?.grounding_score !== null && latest?.grounding_score !== undefined
                ? latest.grounding_score.toFixed(2)
                : "N/A"}
            </div>
          </div>
        </Panel>
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Panel
          title="Hallucination Analytics"
          description="Latest observed hallucination rate across requests."
        >
          <div className="space-y-2 text-sm text-slate-300">
            <div className="rounded-xl border border-white/10 bg-white/5 p-3">
              Latest rate:{" "}
              {latest?.hallucination_rate !== null &&
              latest?.hallucination_rate !== undefined
                ? `${(latest.hallucination_rate * 100).toFixed(1)}%`
                : "No samples yet"}
            </div>
            <div className="rounded-xl border border-white/10 bg-white/5 p-3">
              Avg quality score:{" "}
              {metrics?.avg_quality_score !== null &&
              metrics?.avg_quality_score !== undefined
                ? metrics.avg_quality_score.toFixed(3)
                : "N/A"}
            </div>
          </div>
        </Panel>
        <Panel
          title="Repair Analytics"
          description="Aggregate repairs and invariant rollbacks."
        >
          <div className="space-y-2 text-sm text-slate-300">
            <div className="rounded-xl border border-white/10 bg-white/5 p-3">
              Total repairs: {metrics?.total_repairs ?? 0}
            </div>
            <div className="rounded-xl border border-white/10 bg-white/5 p-3">
              Total rollbacks: {metrics?.total_rollbacks ?? 0}
            </div>
          </div>
        </Panel>
        <Panel
          title="Model Comparison"
          description="Reliability breakdown across active models."
        >
          <div className="space-y-2 text-sm text-slate-300">
            {metrics?.model_breakdown && metrics.model_breakdown.length > 0 ? (
              metrics.model_breakdown.map((m) => (
                <div
                  key={m.model}
                  className="flex items-center justify-between rounded-xl border border-white/10 bg-white/5 p-3 text-xs"
                >
                  <span className="font-mono">{m.model}</span>
                  <span className="text-emerald-300">
                    {m.requests} reqs ·{" "}
                    {m.avg_quality !== null ? m.avg_quality.toFixed(2) : "N/A"}
                  </span>
                </div>
              ))
            ) : (
              <div className="rounded-xl border border-white/10 bg-white/5 p-3 text-xs text-slate-400">
                Send requests to `/v1/chat/completions` or `/generate` to populate.
              </div>
            )}
          </div>
        </Panel>
      </div>
    </Shell>
  );
}
