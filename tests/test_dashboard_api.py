from __future__ import annotations

import json
import pytest
from httpx import ASGITransport, AsyncClient

from evalos.api.app import app
from evalos.api.state import state
from evalos.observability.tracer import RollbackEvent, Trace
from evalos.types import EvaluationResult, RepairRecord


@pytest.fixture(autouse=True)
def _reset_state():
    state.last_trace = None
    state.last_benchmark = None
    state.trace_history.clear()
    state.subscribers.clear()
    yield
    state.last_trace = None
    state.trace_history.clear()
    state.subscribers.clear()


def _make_sample_trace(
    request_id: str = "req-1",
    model: str = "llama3:latest",
    score: float = 0.88,
    repairs: int = 1,
    rollbacks: int = 0,
) -> Trace:
    trace = Trace.start(
        model=model,
        provider="litellm",
        query="Summarize cluster uptime",
        domain="ops",
        request_id=request_id,
    )
    trace.evaluation = EvaluationResult(
        results=[],
        overall_score=score,
        weighted_score=score,
        passed=score >= 0.7,
        failed=[],
    )
    for i in range(repairs):
        trace.repairs.append(
            RepairRecord(
                attempt=i + 1,
                failed_criteria=["clarity"],
                repaired_text="Repaired output text.",
                score_before=0.6,
                score_after=score,
                strategies=["selective"],
                failed_sections=["s1"],
            )
        )
    for i in range(rollbacks):
        trace.rollback_events.append(
            RollbackEvent(
                attempt=i + 1,
                score_before=0.8,
                score_after=0.5,
                timestamp=1.0,
                reason="invariant_violation",
                violated_invariants=["contradiction"],
            )
        )
    trace.grounding = {"grounding_score": 0.92}
    trace.hallucination = {"hallucination_rate": 0.05}
    return trace


@pytest.mark.asyncio
async def test_traces_list_and_detail_endpoints():
    t1 = _make_sample_trace(request_id="req-1", score=0.80, repairs=1)
    t2 = _make_sample_trace(request_id="req-2", score=0.95, repairs=0, rollbacks=1)
    state.record_trace(t1)
    state.record_trace(t2)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/traces")
        assert res.status_code == 200
        traces = res.json()["traces"]
        assert len(traces) == 2
        assert traces[0]["request_id"] == "req-2"
        assert traces[1]["request_id"] == "req-1"

        detail = await client.get("/traces/req-1")
        assert detail.status_code == 200
        assert detail.json()["trace"]["request_id"] == "req-1"

        missing = await client.get("/traces/does-not-exist")
        assert missing.status_code == 404


@pytest.mark.asyncio
async def test_dashboard_metrics_aggregation():
    state.record_trace(_make_sample_trace("req-a", model="gpt-4o-mini", score=0.8, repairs=1, rollbacks=0))
    state.record_trace(_make_sample_trace("req-b", model="gpt-4o-mini", score=0.9, repairs=2, rollbacks=1))

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/dashboard/metrics")
        assert res.status_code == 200
        data = res.json()
        assert data["trace_count"] == 2
        assert data["avg_quality_score"] == pytest.approx(0.85, rel=1e-3)
        assert data["total_repairs"] == 3
        assert data["total_rollbacks"] == 1
        assert len(data["recent_traces"]) == 2
        assert len(data["model_breakdown"]) == 1
        assert data["model_breakdown"][0]["model"] == "gpt-4o-mini"
        assert data["model_breakdown"][0]["requests"] == 2


@pytest.mark.asyncio
async def test_state_subscriber_receives_recorded_trace():
    queue = state.subscribe()
    t = _make_sample_trace("req-sse", score=0.91)
    state.record_trace(t)

    item = queue.get_nowait()
    assert item["request_id"] == "req-sse"
    assert item["quality_score"] == pytest.approx(0.91)
    assert item["grounding_score"] == pytest.approx(0.92)
    state.unsubscribe(queue)


@pytest.mark.asyncio
async def test_dashboard_sse_stream_emits_initial_snapshot():
    from evalos.api.app import dashboard_stream

    state.record_trace(_make_sample_trace("req-stream-init", score=0.94))
    stream_response = await dashboard_stream()
    assert stream_response.media_type == "text/event-stream"

    iterator = stream_response.body_iterator
    first_chunk = await iterator.__anext__()
    if isinstance(first_chunk, bytes):
        first_chunk = first_chunk.decode("utf-8")

    assert "event: trace" in first_chunk
    data_line = next(l for l in first_chunk.splitlines() if l.startswith("data:"))
    payload = json.loads(data_line.removeprefix("data:").strip())
    assert payload["request_id"] == "req-stream-init"
    assert payload["quality_score"] == pytest.approx(0.94)
    await iterator.aclose()
