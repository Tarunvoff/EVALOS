"use client";

import { useEffect, useState } from "react";
import Shell from "@/components/Shell";
import Panel from "@/components/Panel";
import { fetchDashboardMetrics, subscribeDashboardStream } from "@/lib/api";

export default function HallucinationInspectorPage() {
  const [hallucination, setHallucination] = useState<Record<string, unknown> | null>(null);
  const [finalText, setFinalText] = useState<string>("");

  const loadLatest = async () => {
    const metrics = await fetchDashboardMetrics();
    const trace = metrics?.last_trace;
    if (trace && typeof trace === "object") {
      if (trace.hallucination && typeof trace.hallucination === "object") {
        setHallucination(trace.hallucination as Record<string, unknown>);
      }
      if (typeof trace.final_text === "string") {
        setFinalText(trace.final_text);
      }
    }
  };

  useEffect(() => {
    loadLatest();
    const unsub = subscribeDashboardStream(() => {
      loadLatest();
    });
    return unsub;
  }, []);

  const spans = Array.isArray(hallucination?.hallucinated_spans)
    ? (hallucination.hallucinated_spans as string[])
    : [];
  const rate =
    typeof hallucination?.hallucination_rate === "number"
      ? hallucination.hallucination_rate
      : null;

  return (
    <Shell
      title="Hallucination Inspector"
      subtitle="Surface unsupported claims and quantify hallucination risk per response."
    >
      <div className="grid gap-6 lg:grid-cols-[1.05fr_0.95fr]">
        <Panel
          title="Detected Spans"
          description="Claims flagged as unsupported by grounding analysis."
        >
          <div className="space-y-2 text-sm text-slate-300">
            {spans.length > 0 ? (
              spans.map((span, idx) => (
                <div key={idx} className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3">
                  {span}
                </div>
              ))
            ) : (
              <div className="rounded-xl border border-white/10 bg-white/5 p-3 text-xs text-slate-400">
                No hallucinated spans detected in the latest trace.
              </div>
            )}
          </div>
        </Panel>
        <Panel
          title="Risk Summary"
          description="Aggregate hallucination metrics for the response."
        >
          <div className="space-y-3 text-sm text-slate-300">
            <div className="rounded-xl border border-white/10 bg-white/5 p-3">
              Hallucination rate:{" "}
              {rate !== null ? `${(rate * 100).toFixed(1)}%` : "N/A"}
            </div>
            <div className="rounded-xl border border-white/10 bg-white/5 p-3">
              Flagged spans: {spans.length}
            </div>
          </div>
        </Panel>
      </div>

      <div className="mt-6">
        <Panel
          title="Latest Verified Output"
          description="Final text delivered after EvalOS grounding and selective repair."
        >
          <div className="rounded-xl border border-white/10 bg-black/60 p-4 text-sm text-slate-200 whitespace-pre-wrap">
            {finalText || "No trace recorded yet. Run a prompt in Playground."}
          </div>
        </Panel>
      </div>
    </Shell>
  );
}
