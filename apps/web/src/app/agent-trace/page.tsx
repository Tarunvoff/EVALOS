"use client";

import { useEffect, useState } from "react";
import Shell from "@/components/Shell";
import Panel from "@/components/Panel";
import { fetchDashboardMetrics, subscribeDashboardStream } from "@/lib/api";

export default function AgentTracePage() {
  const [agentEval, setAgentEval] = useState<Record<string, unknown> | null>(null);
  const [agentTrace, setAgentTrace] = useState<Record<string, unknown> | null>(null);

  const loadLatest = async () => {
    const metrics = await fetchDashboardMetrics();
    const trace = metrics?.last_trace;
    if (trace && typeof trace === "object") {
      if (trace.agent_evaluation && typeof trace.agent_evaluation === "object") {
        setAgentEval(trace.agent_evaluation as Record<string, unknown>);
      }
      if (trace.agent_trace && typeof trace.agent_trace === "object") {
        setAgentTrace(trace.agent_trace as Record<string, unknown>);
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

  const toolCalls = Array.isArray(agentTrace?.tool_calls)
    ? (agentTrace.tool_calls as Array<Record<string, unknown>>)
    : [];
  const planSteps = Array.isArray(agentTrace?.plan_steps)
    ? (agentTrace.plan_steps as Array<Record<string, unknown>>)
    : [];

  return (
    <Shell
      title="Agent Trace Viewer"
      subtitle="Inspect plan steps, tool calls, and reliability scores across supervised agents."
    >
      <div className="grid gap-6 lg:grid-cols-[1.05fr_0.95fr]">
        <Panel
          title="Plan Steps"
          description="Ordered plan with tool expectations."
        >
          <div className="space-y-2 text-sm text-slate-300">
            {planSteps.length > 0 ? (
              planSteps.map((step, idx) => (
                <div
                  key={idx}
                  className="rounded-xl border border-white/10 bg-white/5 p-3"
                >
                  <div className="flex items-center justify-between">
                    <span>Step {idx + 1}</span>
                    <span className="text-xs uppercase tracking-[0.2em] text-slate-400">
                      {String(step.expected_tool ?? step.tool ?? "step")}
                    </span>
                  </div>
                  <p className="text-xs text-slate-400">
                    {String(step.description ?? step.goal ?? "")}
                  </p>
                </div>
              ))
            ) : (
              <div className="rounded-xl border border-white/10 bg-white/5 p-3 text-xs text-slate-400">
                No agent plan steps recorded in the latest trace.
              </div>
            )}
          </div>
        </Panel>
        <Panel
          title="Tool Calls"
          description="Live tool execution signals and outcomes."
        >
          <div className="space-y-3 text-sm text-slate-300">
            {toolCalls.length > 0 ? (
              toolCalls.map((call, idx) => (
                <div
                  key={idx}
                  className="rounded-xl border border-white/10 bg-black/50 p-3 font-mono text-xs"
                >
                  {String(call.tool_name ?? "tool")} {"->"} status:{" "}
                  {String(call.status ?? "unknown")}
                  {call.latency_ms ? `, latency: ${Number(call.latency_ms).toFixed(1)}ms` : ""}
                </div>
              ))
            ) : (
              <div className="rounded-xl border border-white/10 bg-black/50 p-3 font-mono text-xs text-slate-400">
                No supervised tool calls recorded yet.
              </div>
            )}
          </div>
        </Panel>
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Panel
          title="Reliability Scores"
          description="Agent reliability evaluation metrics."
        >
          <div className="grid gap-3 text-sm text-slate-300">
            <div className="rounded-xl border border-white/10 bg-white/5 p-3">
              tool_correctness_score:{" "}
              {typeof agentEval?.tool_correctness_score === "number"
                ? agentEval.tool_correctness_score.toFixed(2)
                : "N/A"}
            </div>
            <div className="rounded-xl border border-white/10 bg-white/5 p-3">
              planning_score:{" "}
              {typeof agentEval?.planning_score === "number"
                ? agentEval.planning_score.toFixed(2)
                : "N/A"}
            </div>
            <div className="rounded-xl border border-white/10 bg-white/5 p-3">
              reasoning_consistency_score:{" "}
              {typeof agentEval?.reasoning_consistency_score === "number"
                ? agentEval.reasoning_consistency_score.toFixed(2)
                : "N/A"}
            </div>
          </div>
        </Panel>
        <Panel
          title="Hallucinated Tools"
          description="Detect tool usage not present in allowed set."
        >
          <div className="rounded-xl border border-white/10 bg-white/5 p-3 text-sm text-slate-300">
            {agentEval?.hallucinated_tool_usage
              ? `Detected: ${(agentEval.hallucinated_tool_details as string[])?.join(", ")}`
              : "None detected in this trace."}
          </div>
        </Panel>
      </div>
    </Shell>
  );
}
