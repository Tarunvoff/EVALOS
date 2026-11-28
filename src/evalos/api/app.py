from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from evalos.api.openai_schemas import (
    ChatCompletionChoice,
    ChatCompletionChunk,
    ChatCompletionChunkChoice,
    ChatCompletionChunkDelta,
    ChatCompletionRequest,
    ChatCompletionResponse,
    ChatResponseMessage,
    CompletionUsage,
    EvalOSReliabilityMetadata,
    ModelCard,
    ModelListResponse,
)
from evalos.api.schemas import (
    AgentEvalRequest,
    AgentEvalResponse,
    BenchmarkRunRequest,
    BenchmarkRunResponse,
    DashboardMetricsResponse,
    GenerateRequest,
    TraceResponse,
)
from evalos.api.state import state, summarize_trace
from evalos.benchmarks.models import BenchmarkConfig
from evalos.benchmarks.reporting import export_reports
from evalos.benchmarks.runner import BenchmarkRunner, load_run
from evalos.pipeline import Pipeline
from evalos.rag.agent_eval import AgentReliabilityEvaluator
from evalos.rag.validation import validate_agent_trace


def _configure_ollama() -> tuple[str, str]:
    base_url = os.getenv("EVALOS_OLLAMA_BASE_URL", "http://localhost:11434")
    model = os.getenv("EVALOS_OLLAMA_MODEL", "llama3:latest")
    os.environ.setdefault("OLLAMA_API_BASE", base_url)
    return base_url, model


def _resolve_model(provider: str, model: str) -> str:
    if provider == "litellm" and not model.startswith("ollama/"):
        return f"ollama/{model}"
    return model


@asynccontextmanager
async def lifespan(app: FastAPI):
    _configure_ollama()
    yield


app = FastAPI(
    title="EvalOS API",
    version="0.2.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# OpenAI-Compatible Reverse Proxy Gateway Endpoints
# ---------------------------------------------------------------------------

@app.get("/v1/models", response_model=ModelListResponse)
async def list_models() -> ModelListResponse:
    _, default_model = _configure_ollama()
    models = [
        ModelCard(id="evalos-reliability-runtime", owned_by="evalos"),
        ModelCard(id=default_model, owned_by="ollama"),
    ]
    return ModelListResponse(data=models)


@app.get("/v1/models/{model_id}")
async def get_model(model_id: str) -> ModelCard:
    return ModelCard(id=model_id, owned_by="evalos")


@app.post("/v1/chat/completions")
async def chat_completions(request: ChatCompletionRequest) -> Any:
    provider = os.getenv("EVALOS_PROVIDER", "litellm")
    resolved_model = _resolve_model(provider, request.model)

    pipeline = Pipeline(
        model=resolved_model,
        provider=provider,
        repair_strategy=request.repair_strategy or "selective",
        max_repairs=request.max_repairs or 2,
    )

    messages_payload = [m.model_dump() for m in request.messages]

    if request.stream:
        return StreamingResponse(
            _stream_openai_chat(pipeline, request, messages_payload),
            media_type="text/event-stream",
        )

    response = await pipeline.generate(
        messages=messages_payload,
        optimize_for=request.optimize_for,
        domain=request.domain,
        retrieved_documents=request.retrieved_documents,
        citations=request.citations,
        agent_trace=request.agent_trace,
        claim_map=request.claim_map,
        claim_dependencies=request.claim_dependencies,
    )

    if response.trace:
        state.record_trace(response.trace)

    usage = CompletionUsage(
        prompt_tokens=response.metrics.usage.prompt_tokens,
        completion_tokens=response.metrics.usage.completion_tokens,
        total_tokens=response.metrics.usage.total_tokens,
    )
    reliability_meta = EvalOSReliabilityMetadata(
        repairs=response.metrics.repairs,
        quality_score=response.metrics.weighted_quality_score,
        rollback_count=response.metrics.rollback_count,
        grounding_score=response.metrics.grounding_score,
        citation_accuracy=response.metrics.citation_accuracy,
        invariants_verified=True,
        trace_id=response.trace.request_id if response.trace else None,
    )

    openai_resp = ChatCompletionResponse(
        model=request.model,
        choices=[
            ChatCompletionChoice(
                index=0,
                message=ChatResponseMessage(role="assistant", content=response.text),
                finish_reason="stop",
            )
        ],
        usage=usage,
        evalos=reliability_meta,
    )

    headers = {
        "X-EvalOS-Repairs": str(response.metrics.repairs),
        "X-EvalOS-Quality-Score": f"{response.metrics.weighted_quality_score:.3f}",
        "X-EvalOS-Rollback-Count": str(response.metrics.rollback_count),
        "X-EvalOS-Invariants-Verified": "true",
    }
    return JSONResponse(content=openai_resp.model_dump(mode="json"), headers=headers)


async def _stream_openai_chat(
    pipeline: Pipeline,
    request: ChatCompletionRequest,
    messages_payload: list[dict[str, Any]],
) -> AsyncIterator[str]:
    completion_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    created_ts = int(time.time())

    initial_chunk = ChatCompletionChunk(
        id=completion_id,
        created=created_ts,
        model=request.model,
        choices=[
            ChatCompletionChunkChoice(
                index=0,
                delta=ChatCompletionChunkDelta(role="assistant"),
                finish_reason=None,
            )
        ],
    )
    yield f"data: {initial_chunk.model_dump_json()}\n\n"

    async for event in pipeline.stream(
        messages=messages_payload,
        optimize_for=request.optimize_for,
        domain=request.domain,
        retrieved_documents=request.retrieved_documents,
        citations=request.citations,
        agent_trace=request.agent_trace,
        claim_map=request.claim_map,
        claim_dependencies=request.claim_dependencies,
    ):
        if event.type == "text" and event.data:
            text_delta = event.data if isinstance(event.data, str) else str(event.data)
            chunk = ChatCompletionChunk(
                id=completion_id,
                created=created_ts,
                model=request.model,
                choices=[
                    ChatCompletionChunkChoice(
                        index=0,
                        delta=ChatCompletionChunkDelta(content=text_delta),
                        finish_reason=None,
                    )
                ],
            )
            yield f"data: {chunk.model_dump_json()}\n\n"
        elif event.type == "done":
            if isinstance(event.data, dict) and event.data.get("trace"):
                state.last_trace = event.data.get("trace")
            finish_chunk = ChatCompletionChunk(
                id=completion_id,
                created=created_ts,
                model=request.model,
                choices=[
                    ChatCompletionChunkChoice(
                        index=0,
                        delta=ChatCompletionChunkDelta(),
                        finish_reason="stop",
                    )
                ],
            )
            yield f"data: {finish_chunk.model_dump_json()}\n\n"

    yield "data: [DONE]\n\n"


# ---------------------------------------------------------------------------
# Legacy & Internal EvalOS Endpoints
# ---------------------------------------------------------------------------

@app.post("/generate")
async def generate(request: GenerateRequest) -> Any:
    provider = request.provider or os.getenv("EVALOS_PROVIDER", "litellm")
    base_url, default_model = _configure_ollama()
    model = request.model or os.getenv("EVALOS_MODEL", default_model)
    resolved_model = _resolve_model(provider, model)

    pipeline = Pipeline(model=resolved_model, provider=provider)

    if request.stream:
        return StreamingResponse(
            _stream_generate(pipeline, request),
            media_type="text/event-stream",
        )

    response = await pipeline.generate(
        query=request.prompt,
        optimize_for=request.optimize_for,
        domain=request.domain,
        retrieved_documents=request.retrieved_documents,
        citations=request.citations,
        agent_trace=request.agent_trace,
        claim_map=request.claim_map,
        claim_dependencies=request.claim_dependencies,
    )
    if response.trace:
        state.record_trace(response.trace)
    return response.model_dump(mode="json")


async def _stream_generate(pipeline: Pipeline, request: GenerateRequest) -> AsyncIterator[str]:
    async for event in pipeline.stream(
        query=request.prompt,
        optimize_for=request.optimize_for,
        domain=request.domain,
        retrieved_documents=request.retrieved_documents,
        citations=request.citations,
        agent_trace=request.agent_trace,
        claim_map=request.claim_map,
        claim_dependencies=request.claim_dependencies,
    ):
        payload = event.data
        if hasattr(payload, "model_dump"):
            payload = payload.model_dump(mode="json")
        yield f"event: {event.type}\n" f"data: {json.dumps(payload)}\n\n"
        if event.type == "done" and isinstance(payload, dict) and payload.get("trace"):
            state.record_trace(payload["trace"])


@app.post("/trace", response_model=TraceResponse)
async def trace(request: GenerateRequest) -> TraceResponse:
    provider = request.provider or os.getenv("EVALOS_PROVIDER", "litellm")
    base_url, default_model = _configure_ollama()
    model = request.model or os.getenv("EVALOS_MODEL", default_model)
    resolved_model = _resolve_model(provider, model)

    pipeline = Pipeline(model=resolved_model, provider=provider)
    response = await pipeline.generate(
        query=request.prompt,
        optimize_for=request.optimize_for,
        domain=request.domain,
        retrieved_documents=request.retrieved_documents,
        citations=request.citations,
        agent_trace=request.agent_trace,
        claim_map=request.claim_map,
        claim_dependencies=request.claim_dependencies,
    )
    if not response.trace:
        raise HTTPException(status_code=500, detail="Trace not available")
    state.record_trace(response.trace)
    return TraceResponse(trace=response.trace.model_dump(mode="json"))


@app.post("/benchmark/run", response_model=BenchmarkRunResponse)
async def run_benchmark(request: BenchmarkRunRequest) -> BenchmarkRunResponse:
    base_url, default_model = _configure_ollama()
    provider = request.provider or os.getenv("EVALOS_PROVIDER", "litellm")
    model = request.model or os.getenv("EVALOS_MODEL", default_model)
    resolved_model = _resolve_model(provider, model)

    config = BenchmarkConfig(
        model=resolved_model,
        provider=provider,
        output_dir=request.output_dir,
    )
    runner = BenchmarkRunner(config)
    run = await runner.run(strategies=request.strategies, export=False)
    output_dir = export_reports(run)
    state.last_benchmark = run
    return BenchmarkRunResponse(
        output_dir=str(output_dir),
        run_id=output_dir.name,
        result_path=str(output_dir / "benchmark_results.json"),
    )


@app.get("/benchmark/results")
async def benchmark_results(run: str) -> Any:
    if not Path(run).exists():
        raise HTTPException(status_code=404, detail="Run file not found")
    run_data = load_run(run)
    return run_data.model_dump(mode="json")


@app.get("/traces")
async def list_traces(limit: int = 50) -> dict[str, Any]:
    traces = [summarize_trace(t) for t in reversed(state.trace_history)]
    return {"traces": traces[:limit]}


@app.get("/traces/{request_id}", response_model=TraceResponse)
async def get_trace(request_id: str) -> TraceResponse:
    found = state.get_trace(request_id)
    if not found:
        raise HTTPException(status_code=404, detail="Trace not found")
    return TraceResponse(trace=found.model_dump(mode="json"))


@app.get("/dashboard/stream")
async def dashboard_stream() -> StreamingResponse:
    async def event_generator() -> AsyncIterator[str]:
        queue = state.subscribe()
        try:
            # Emit initial snapshot of last trace if available
            if state.last_trace is not None:
                yield f"event: trace\ndata: {json.dumps(summarize_trace(state.last_trace))}\n\n"
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"event: trace\ndata: {json.dumps(item)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            state.unsubscribe(queue)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.get("/dashboard/metrics", response_model=DashboardMetricsResponse)
async def dashboard_metrics() -> DashboardMetricsResponse:
    summary = None
    benchmark_results_list: list[dict[str, Any]] = []
    if state.last_benchmark:
        summary = {
            "run_id": state.last_benchmark.config.run_id,
            "result_count": len(state.last_benchmark.results),
        }
        benchmark_results_list = [
            r.model_dump(mode="json") for r in state.last_benchmark.results
        ]

    summaries = [summarize_trace(t) for t in state.trace_history]
    quality_values = [
        s["quality_score"] for s in summaries if s.get("quality_score") is not None
    ]
    avg_quality = (
        round(sum(quality_values) / len(quality_values), 4) if quality_values else None
    )
    total_repairs = sum(s["repairs"] for s in summaries)
    total_rollbacks = sum(s["rollback_count"] for s in summaries)

    by_model: dict[str, dict[str, Any]] = {}
    for s in summaries:
        m = s["model"]
        bucket = by_model.setdefault(
            m, {"model": m, "count": 0, "quality_sum": 0.0, "quality_n": 0, "repairs": 0}
        )
        bucket["count"] += 1
        bucket["repairs"] += s["repairs"]
        if s.get("quality_score") is not None:
            bucket["quality_sum"] += float(s["quality_score"])
            bucket["quality_n"] += 1

    model_breakdown = [
        {
            "model": b["model"],
            "requests": b["count"],
            "avg_quality": round(b["quality_sum"] / b["quality_n"], 4)
            if b["quality_n"]
            else None,
            "repairs": b["repairs"],
        }
        for b in by_model.values()
    ]

    trace_payload = state.last_trace.model_dump(mode="json") if state.last_trace else None
    return DashboardMetricsResponse(
        benchmark_summary=summary,
        last_trace=trace_payload,
        trace_count=len(summaries),
        avg_quality_score=avg_quality,
        total_repairs=total_repairs,
        total_rollbacks=total_rollbacks,
        recent_traces=list(reversed(summaries[-20:])),
        model_breakdown=model_breakdown,
        last_benchmark_results=benchmark_results_list,
    )


@app.get("/hallucinations")
async def hallucinations() -> Any:
    if not state.last_trace:
        raise HTTPException(status_code=404, detail="No trace available")
    return state.last_trace.hallucination


@app.get("/grounding")
async def grounding() -> Any:
    if not state.last_trace:
        raise HTTPException(status_code=404, detail="No trace available")
    return state.last_trace.grounding


@app.post("/agent/eval", response_model=AgentEvalResponse)
async def agent_eval(request: AgentEvalRequest) -> AgentEvalResponse:
    validation = validate_agent_trace(agent_trace=request.agent_trace)
    evaluator = AgentReliabilityEvaluator()
    result = evaluator.evaluate(trace=validation.trace)
    return AgentEvalResponse(**result.model_dump())
