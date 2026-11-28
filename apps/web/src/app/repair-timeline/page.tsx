"use client";

import { useEffect, useState } from "react";
import Shell from "@/components/Shell";
import Panel from "@/components/Panel";
import {
  TraceSummary,
  fetchTraceDetail,
  fetchTraces,
  subscribeDashboardStream,
} from "@/lib/api";

type RepairAttemptItem = {
  attempt: number;
  score_before?: number;
  score_after?: number;
  failed_criteria?: string[];
  sections_modified?: string[];
  strategy?: string;
};

type RollbackItem = {
  attempt: number;
  score_before: number;
  score_after: number;
  reason?: string;
  violated_invariants?: string[];
};

const fallbackAttempts: RepairAttemptItem[] = [
  {
    attempt: 1,
    score_before: 0.58,
    score_after: 0.71,
    failed_criteria: ["factuality"],
    sections_modified: ["s1"],
    strategy: "selective",
  },
  {
    attempt: 2,
    score_before: 0.71,
    score_after: 0.89,
    failed_criteria: ["citations"],
    sections_modified: ["s2"],
    strategy: "selective",
  },
];

export default function RepairTimelinePage() {
  const [traces, setTraces] = useState<TraceSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<Record<string, unknown> | null>(null);

  useEffect(() => {
    let active = true;
    fetchTraces(20).then((items) => {
      if (!active) return;
      setTraces(items);
      if (items.length > 0) {
        setSelectedId(items[0].request_id);
      }
    });

    const unsub = subscribeDashboardStream((trace) => {
      setTraces((prev) => [trace, ...prev.filter((t) => t.request_id !== trace.request_id)]);
      setSelectedId(trace.request_id);
    });
    return () => {
      active = false;
      unsub();
    };
  }, []);

  useEffect(() => {
    if (!selectedId) return;
    fetchTraceDetail(selectedId).then((data) => setDetail(data));
  }, [selectedId]);

  const repairs = Array.isArray(detail?.repairs)
    ? (detail.repairs as RepairAttemptItem[])
    : fallbackAttempts;
  const rollbacks = Array.isArray(detail?.rollback_events)
    ? (detail.rollback_events as RollbackItem[])
    : [];
  const initialText = typeof detail?.initial_text === "string" ? detail.initial_text : null;
  const finalText = typeof detail?.final_text === "string" ? detail.final_text : null;

  return (
    <Shell
      title="Repair Timeline Viewer"
      subtitle="Visualize repair attempts, rollbacks, and before/after improvement deltas."
    >
      {traces.length > 0 && (
        <div className="mb-6 flex flex-wrap items-center gap-3">
          <span className="text-xs uppercase tracking-[0.2em] text-slate-400">
            Select Trace:
          </span>
          <select
            value={selectedId ?? ""}
            onChange={(e) => setSelectedId(e.target.value)}
            className="rounded-xl border border-white/15 bg-black/60 px-3 py-2 text-xs text-slate-200"
          >
            {traces.map((t) => (
              <option key={t.request_id} value={t.request_id}>
                {t.model} · {t.query.slice(0, 40)} ({t.repairs} repairs, {t.rollback_count} rollbacks)
              </option>
            ))}
          </select>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-[1.1fr_0.9fr]">
        <Panel
          title="Timeline"
          description="Chronological trace of repair attempts with score deltas."
        >
          <div className="space-y-3 text-sm text-slate-300">
            {repairs.length === 0 ? (
              <div className="rounded-xl border border-white/10 bg-white/5 p-3 text-slate-400">
                Initial generation passed all criteria; zero repairs required.
              </div>
            ) : (
              repairs.map((item) => (
                <div
                  key={item.attempt}
                  className="rounded-xl border border-white/10 bg-white/5 p-3"
                >
                  <div className="flex items-center justify-between">
                    <span>Attempt {item.attempt}</span>
                    <span className="text-emerald-300">
                      {item.score_before !== undefined ? item.score_before.toFixed(2) : "—"} {"->"}{" "}
                      {item.score_after !== undefined ? item.score_after.toFixed(2) : "—"}
                    </span>
                  </div>
                  <div className="mt-1 text-xs text-slate-400">
                    Failed: {(item.failed_criteria ?? []).join(", ") || "none"} · Sections:{" "}
                    {(item.sections_modified ?? []).join(", ") || "full"}
                  </div>
                </div>
              ))
            )}
          </div>
        </Panel>

        <Panel
          title="Rollback Guard"
          description="Repairs that violate hard invariants or reduce quality are reverted."
        >
          <div className="space-y-3 text-sm text-slate-300">
            <div className="rounded-xl border border-white/10 bg-white/5 p-3">
              Rollback events in trace: {rollbacks.length}
            </div>
            {rollbacks.length > 0 ? (
              rollbacks.map((rb, idx) => (
                <div
                  key={idx}
                  className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs"
                >
                  <div>
                    Attempt {rb.attempt}: {rb.score_before.toFixed(2)} {"->"} {rb.score_after.toFixed(2)}
                  </div>
                  <div className="text-amber-300">
                    Reason: {rb.reason || "invariant_violation"}{" "}
                    {rb.violated_invariants?.length
                      ? `(${rb.violated_invariants.join(", ")})`
                      : ""}
                  </div>
                </div>
              ))
            ) : (
              <div className="rounded-xl border border-white/10 bg-white/5 p-3 text-xs text-slate-400">
                No rollback violations triggered for this trace.
              </div>
            )}
          </div>
        </Panel>
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Panel
          title="Before Repair (Initial)"
          description="Baseline completion prior to selective section repair."
        >
          <div className="max-h-60 overflow-y-auto rounded-xl border border-white/10 bg-black/50 p-3 font-mono text-xs text-slate-300 whitespace-pre-wrap">
            {initialText || "No live trace selected yet. Run a request in Playground."}
          </div>
        </Panel>
        <Panel
          title="After Repair (Verified Output)"
          description="Final verified output delivered after invariant checks."
        >
          <div className="max-h-60 overflow-y-auto rounded-xl border border-white/10 bg-black/50 p-3 font-mono text-xs text-emerald-200 whitespace-pre-wrap">
            {finalText || "No live trace selected yet. Run a request in Playground."}
          </div>
        </Panel>
      </div>
    </Shell>
  );
}
