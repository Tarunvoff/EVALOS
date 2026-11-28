"use client";

import { useEffect, useState } from "react";
import Shell from "@/components/Shell";
import Panel from "@/components/Panel";
import { fetchDashboardMetrics, subscribeDashboardStream } from "@/lib/api";

type ClaimItem = {
  claim?: string;
  external_claim_id?: string;
  support_score?: number;
  reason?: string;
  supporting_doc_id?: string;
};

export default function GroundingViewerPage() {
  const [grounding, setGrounding] = useState<Record<string, unknown> | null>(null);
  const [docs, setDocs] = useState<Array<Record<string, unknown>>>([]);

  const loadLatest = async () => {
    const metrics = await fetchDashboardMetrics();
    const trace = metrics?.last_trace;
    if (trace && typeof trace === "object") {
      if (trace.grounding && typeof trace.grounding === "object") {
        setGrounding(trace.grounding as Record<string, unknown>);
      }
      if (Array.isArray(trace.retrieval_inputs)) {
        setDocs(trace.retrieval_inputs as Array<Record<string, unknown>>);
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

  const supported = Array.isArray(grounding?.supported_claims)
    ? (grounding.supported_claims as ClaimItem[])
    : [];
  const partial = Array.isArray(grounding?.partially_supported_claims)
    ? (grounding.partially_supported_claims as ClaimItem[])
    : [];
  const unsupported = Array.isArray(grounding?.unsupported_claims)
    ? (grounding.unsupported_claims as ClaimItem[])
    : [];

  const allClaims = [
    ...supported.map((c, i) => ({
      id: c.external_claim_id || `sup_${i + 1}`,
      text: c.claim || "",
      status: "supported",
      reason: c.reason || "aligned",
      score: c.support_score ?? 1.0,
    })),
    ...partial.map((c, i) => ({
      id: c.external_claim_id || `part_${i + 1}`,
      text: c.claim || "",
      status: "partial",
      reason: c.reason || "partial_overlap",
      score: c.support_score ?? 0.5,
    })),
    ...unsupported.map((c, i) => ({
      id: c.external_claim_id || `unsup_${i + 1}`,
      text: c.claim || "",
      status: "unsupported",
      reason: c.reason || "ungrounded",
      score: c.support_score ?? 0.0,
    })),
  ];

  const groundingScore =
    typeof grounding?.grounding_score === "number"
      ? grounding.grounding_score.toFixed(3)
      : "N/A";

  return (
    <Shell
      title="RAG Grounding Viewer"
      subtitle="Track claim-level grounding, citations, and provenance across retrieved docs."
    >
      <div className="grid gap-6 lg:grid-cols-[1.1fr_0.9fr]">
        <Panel
          title="Claim Verification"
          description="Sentence-level claims evaluated against retrieved evidence."
        >
          <div className="space-y-2 text-sm text-slate-300">
            {allClaims.length > 0 ? (
              allClaims.map((claim) => (
                <div
                  key={claim.id}
                  className="rounded-xl border border-white/10 bg-white/5 p-3"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-xs text-slate-400">{claim.id}</span>
                    <span
                      className={`text-xs uppercase tracking-[0.2em] ${
                        claim.status === "supported"
                          ? "text-emerald-300"
                          : claim.status === "partial"
                          ? "text-amber-300"
                          : "text-rose-300"
                      }`}
                    >
                      {claim.status} ({claim.score.toFixed(2)})
                    </span>
                  </div>
                  {claim.text && (
                    <p className="mt-1 text-xs text-slate-200">{claim.text}</p>
                  )}
                  <p className="mt-1 text-[11px] text-slate-400">Reason: {claim.reason}</p>
                </div>
              ))
            ) : (
              <div className="rounded-xl border border-white/10 bg-white/5 p-3 text-xs text-slate-400">
                No grounding trace recorded yet. Submit a RAG request with `retrieved_documents`.
              </div>
            )}
          </div>
        </Panel>
        <Panel
          title="Evidence Panel"
          description="Retrieved documents provided to the grounding verifier."
        >
          <div className="space-y-3 text-sm text-slate-300">
            {docs.length > 0 ? (
              docs.map((doc, idx) => (
                <div
                  key={String(doc.id ?? idx)}
                  className="rounded-xl border border-white/10 bg-black/50 p-3 font-mono text-xs"
                >
                  <div className="mb-1 text-emerald-300">
                    [{String(doc.id ?? `doc_${idx + 1}`)}]
                  </div>
                  {String(doc.text ?? doc.content ?? "")}
                </div>
              ))
            ) : (
              <div className="rounded-xl border border-white/10 bg-black/50 p-3 font-mono text-xs text-slate-400">
                No retrieved documents attached to the latest trace.
              </div>
            )}
          </div>
        </Panel>
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Panel
          title="Grounding Summary"
          description="Aggregate grounding score and claim counts."
        >
          <div className="space-y-3 text-sm text-slate-300">
            <div className="rounded-xl border border-white/10 bg-white/5 p-3">
              Grounding score: {groundingScore}
            </div>
            <div className="rounded-xl border border-white/10 bg-white/5 p-3">
              Supported: {supported.length} · Partial: {partial.length} · Unsupported:{" "}
              {unsupported.length}
            </div>
          </div>
        </Panel>
        <Panel
          title="Deterministic Checks"
          description="Polarity, numeric bounds, and named entity invariants."
        >
          <div className="space-y-2 text-xs text-slate-300">
            <div className="rounded-xl border border-white/10 bg-white/5 p-3">
              Polarity & antonym contradiction checks active
            </div>
            <div className="rounded-xl border border-white/10 bg-white/5 p-3">
              Numeric & temporal precision verifier active
            </div>
          </div>
        </Panel>
      </div>
    </Shell>
  );
}
