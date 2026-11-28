"use client";

import { useEffect, useMemo, useState } from "react";
import Shell from "@/components/Shell";
import Panel from "@/components/Panel";
import { API_BASE, fetchDashboardMetrics } from "@/lib/api";
import {
  Bar,
  BarChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

const fallbackComparisons = [
  { strategy: "vanilla", quality: 0.62, tokens: 620 },
  { strategy: "retry", quality: 0.71, tokens: 940 },
  { strategy: "best_of_n", quality: 0.78, tokens: 1280 },
  { strategy: "evalos", quality: 0.91, tokens: 780 },
];

export default function BenchmarksPage() {
  const [results, setResults] = useState<Array<Record<string, unknown>>>([]);
  const [running, setRunning] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const loadMetrics = async () => {
    const metrics = await fetchDashboardMetrics();
    if (metrics?.last_benchmark_results && metrics.last_benchmark_results.length > 0) {
      setResults(metrics.last_benchmark_results);
    }
  };

  useEffect(() => {
    loadMetrics();
  }, []);

  const handleRunBenchmark = async () => {
    setRunning(true);
    setStatusMsg(null);
    try {
      const res = await fetch(`${API_BASE}/benchmark/run`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setStatusMsg(`Completed run: ${data.run_id}`);
      await loadMetrics();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Benchmark failed");
    } finally {
      setRunning(false);
    }
  };

  const chartData = useMemo(() => {
    if (results.length === 0) return fallbackComparisons;
    const grouped: Record<string, { qSum: number; tSum: number; count: number }> = {};
    for (const r of results) {
      const strategy = String(r.strategy ?? "unknown");
      const entry = grouped[strategy] || { qSum: 0, tSum: 0, count: 0 };
      entry.qSum += Number(r.quality_score ?? 0);
      entry.tSum += Number(r.total_tokens ?? 0);
      entry.count += 1;
      grouped[strategy] = entry;
    }
    return Object.entries(grouped).map(([strategy, vals]) => ({
      strategy,
      quality: Number((vals.qSum / vals.count).toFixed(3)),
      tokens: Math.round(vals.tSum / vals.count),
    }));
  }, [results]);

  return (
    <Shell
      title="Benchmark Dashboard"
      subtitle="Compare vanilla, retry, best-of-N, and EvalOS runtime across multiple domains."
    >
      <div className="mb-6 flex flex-wrap items-center gap-4">
        <button
          onClick={handleRunBenchmark}
          disabled={running}
          className="rounded-xl bg-emerald-400 px-4 py-2 text-xs font-semibold text-slate-950 transition hover:bg-emerald-300 disabled:opacity-50"
        >
          {running ? "Running Benchmark..." : "Run Benchmark Suite"}
        </button>
        {statusMsg && <span className="text-xs text-slate-300">{statusMsg}</span>}
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Panel
          title="Quality by Strategy"
          description={
            results.length > 0
              ? "Live benchmark run results."
              : "Preview chart (run benchmark suite for live data)."
          }
        >
          <div className="h-60 min-w-0">
            <ResponsiveContainer width="100%" height="100%" minWidth={1} minHeight={1}>
              <BarChart data={chartData}>
                <XAxis dataKey="strategy" tick={{ fill: "#94a3b8", fontSize: 12 }} />
                <YAxis domain={[0, 1]} tick={{ fill: "#94a3b8", fontSize: 12 }} />
                <Tooltip
                  cursor={{ fill: "rgba(255,255,255,0.05)" }}
                  contentStyle={{
                    background: "rgba(10, 15, 25, 0.9)",
                    border: "1px solid rgba(255,255,255,0.1)",
                    borderRadius: 12,
                    color: "#e2e8f0",
                    fontSize: 12,
                  }}
                />
                <Bar dataKey="quality" fill="#2fd4b6" radius={[8, 8, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Panel>
        <Panel
          title="Average Token Consumption"
          description="Tokens consumed per request across strategies."
        >
          <div className="h-60 min-w-0">
            <ResponsiveContainer width="100%" height="100%" minWidth={1} minHeight={1}>
              <BarChart data={chartData}>
                <XAxis dataKey="strategy" tick={{ fill: "#94a3b8", fontSize: 12 }} />
                <YAxis tick={{ fill: "#94a3b8", fontSize: 12 }} />
                <Tooltip
                  cursor={{ fill: "rgba(255,255,255,0.05)" }}
                  contentStyle={{
                    background: "rgba(10, 15, 25, 0.9)",
                    border: "1px solid rgba(255,255,255,0.1)",
                    borderRadius: 12,
                    color: "#e2e8f0",
                    fontSize: 12,
                  }}
                />
                <Bar dataKey="tokens" fill="#f6c36b" radius={[8, 8, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Panel>
      </div>
    </Shell>
  );
}
