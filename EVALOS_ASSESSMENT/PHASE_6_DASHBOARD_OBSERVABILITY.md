# Phase 6: Real-Time Observability State, SSE Trace Streaming, & Live Dashboard UI

## 1. Executive Summary

Phase 6 connects the EvalOS backend reliability runtime with the Next.js developer dashboard (`apps/web`). It transforms the web interface from static mocked screens into a reactive observability suite connected via REST endpoints and Server-Sent Events (SSE).

---

## 2. Architecture & Components

```
                +---------------------------------------------+
                |    LLM Generations / Tool Calls / Repairs   |
                +----------------------+----------------------+
                                       |
                                       v
                +---------------------------------------------+
                |     AppState (Trace Ring Buffer & Queue)    |
                | - deque(maxlen=100)                         |
                | - Multi-client broadcast queues             |
                | - Dynamic metrics aggregation               |
                +-----------+---------------------+-----------+
                            |                     |
               REST /traces |                     | SSE /dashboard/stream
                            v                     v
                +---------------------------------------------+
                |            Next.js Frontend (apps/web)      |
                | - lib/api.ts (EventSource & typed fetchers) |
                | - DashboardPage: Live reliability area chart|
                | - RepairTimelinePage: Rollbacks & deltas    |
                | - GroundingViewerPage: Sentence claims & doc|
                | - HallucinationInspectorPage: Risk & spans  |
                | - AgentTracePage: Plans, calls, & safety    |
                | - BenchmarksPage: Live strategy runs        |
                +---------------------------------------------+
```

### Key Modules:
- **`src/evalos/api/state.py`**:
  - `AppState.trace_history`: Ring buffer retaining the last 100 executed traces.
  - `AppState.subscribers`: List of `asyncio.Queue` subscribers receiving trace events.
  - `summarize_trace()`: Normalizes traces into a consistent summary schema.
- **`src/evalos/api/app.py`**:
  - `GET /traces`: Lists recent execution traces.
  - `GET /traces/{request_id}`: Retrieves full trace details.
  - `GET /dashboard/stream`: Server-Sent Events (SSE) stream broadcasting live traces with keep-alives.
  - `GET /dashboard/metrics`: Extended with aggregate quality metrics, repair counts, and model breakdown.
- **`apps/web/src/lib/api.ts`**:
  - Client interface with fallback handling for offline or development environments.
  - `subscribeDashboardStream()` wraps `EventSource` and manages reconnection.

---

## 3. Automated Validation

- **Backend Test Suite**: `tests/test_dashboard_api.py` covering:
  1. `test_traces_list_and_detail_endpoints`
  2. `test_dashboard_metrics_aggregation`
  3. `test_state_subscriber_receives_recorded_trace`
  4. `test_dashboard_sse_stream_emits_initial_snapshot`
- **Total Test Count**: **126 tests passing** across 16 test suites.
- **Frontend Typecheck**: `npx tsc --noEmit` cleanly passed with 0 errors.
