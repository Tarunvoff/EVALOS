from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from evalos.benchmarks.models import BenchmarkRun
from evalos.observability.tracer import Trace


def summarize_trace(trace: Trace) -> dict[str, Any]:
    """Return a compact, dashboard-ready summary of a Trace."""
    quality_score: float | None = None
    if trace.evaluation is not None:
        quality_score = trace.evaluation.weighted_score
    elif trace.repairs:
        quality_score = trace.repairs[-1].score_after

    grounding_score = (
        trace.grounding.get("grounding_score")
        if isinstance(trace.grounding, dict)
        else None
    )
    hallucination_rate = (
        trace.hallucination.get("hallucination_rate")
        if isinstance(trace.hallucination, dict)
        else None
    )

    return {
        "request_id": trace.request_id,
        "model": trace.model,
        "provider": trace.provider,
        "domain": trace.domain,
        "query": trace.query,
        "start_ts": trace.start_ts,
        "latency_ms": trace.latency_ms,
        "outcome": trace.outcome,
        "quality_score": quality_score,
        "repairs": len(trace.repairs),
        "rollback_count": len(trace.rollback_events),
        "grounding_score": grounding_score,
        "hallucination_rate": hallucination_rate,
        "total_tokens": trace.token_usage.total_tokens if trace.token_usage else 0,
    }


@dataclass
class AppState:
    last_trace: Trace | None = None
    last_benchmark: BenchmarkRun | None = None
    trace_history: deque[Trace] = field(default_factory=lambda: deque(maxlen=100))
    subscribers: list[asyncio.Queue[dict[str, Any]]] = field(default_factory=list)

    def record_trace(self, trace: Trace | dict[str, Any]) -> None:
        """Record a completed trace and notify live dashboard SSE subscribers."""
        if isinstance(trace, dict):
            trace = Trace.model_validate(trace)
        self.last_trace = trace
        self.trace_history.append(trace)
        summary = summarize_trace(trace)
        for queue in list(self.subscribers):
            try:
                queue.put_nowait(summary)
            except asyncio.QueueFull:
                pass

    def get_trace(self, request_id: str) -> Trace | None:
        for trace in reversed(self.trace_history):
            if trace.request_id == request_id:
                return trace
        if self.last_trace and self.last_trace.request_id == request_id:
            return self.last_trace
        return None

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=50)
        self.subscribers.append(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        if queue in self.subscribers:
            self.subscribers.remove(queue)


state = AppState()
