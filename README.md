<p align="center">
  <img src="assets/banner.png" alt="EvalOS Banner" width="100%">
</p>

# EvalOS

Inline reliability runtime for LLM applications: verify, repair, and rollback.

[![ci](https://github.com/Tarunvoff/EVALOS/actions/workflows/ci.yml/badge.svg)](https://github.com/Tarunvoff/EVALOS/actions/workflows/ci.yml)
[![Version](https://img.shields.io/badge/version-0.1.0-blue.svg)](pyproject.toml)
[![Python](https://img.shields.io/badge/python-%3E%3D3.11-blue.svg)](pyproject.toml)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

## Summary

Production language model pipelines can emit factual contradictions, dropped citations, and invalid tool arguments. Most evaluation frameworks log these errors after generation finishes and traces persist to storage. EvalOS inspects responses in flight, repairs failing text sections without regenerating entire completions, checks rollback invariants, and validates agent tool calls before execution.

## Demo

<!-- TODO: Add terminal recording or architecture diagram demo (e.g., asciinema recording or demo GIF) -->

## Features

- **Deterministic grounding** — Checks sentence-level claim support against context documents using polarity, numeric, and entity matching without extra model calls.
- **Selective section repair** — Edits only failing sentences or sections while keeping unaffected text, formatting, and valid citation tags intact.
- **Invariant rollback protection** — Reverts candidate edits to the pre-repair text if hard safety rules fail or overall quality scores drop.
- **Adaptive threshold memory** — Tracks model error trends with exponential time decay to adjust evaluation criteria dynamically.
- **OpenAI-compatible proxy** — Exposes a `/v1/chat/completions` endpoint supporting streaming SSE and reliability headers for drop-in integration.
- **Live tool supervision** — Validates agent tool calls against schemas before execution, blocking directory traversal, shell injection, and repeating call loops.

## Installation

Install using `uv` or `pip`:

```bash
# Clone the repository
git clone https://github.com/Tarunvoff/EVALOS.git
cd EVALOS

# Install package in editable mode
uv pip install -e .

# Optional dependency groups
uv pip install -e ".[dev,bench,api]"
```

## Quickstart

Run a supervised tool call locally with schema validation and safety checks (no API keys required):

```python
import asyncio
from pydantic import BaseModel, Field
from evalos.agent import LiveToolSupervisor, ToolDefinition, ToolInvocation

class SearchParams(BaseModel):
    query: str
    limit: int = Field(default=5, le=20)

supervisor = LiveToolSupervisor(
    tools=[ToolDefinition(name="search", parameters_schema=SearchParams)],
    block_destructive=True,
)

async def search(query: str, limit: int = 5):
    return [{"title": "EvalOS Documentation", "status": "active"}]

async def main():
    result = await supervisor.execute_supervised(
        tool_fn=search,
        invocation=ToolInvocation(tool_name="search", arguments={"query": "runtime", "limit": 5}),
    )
    print(f"Status: {result.status}")
    print(f"Result: {result.result}")

asyncio.run(main())
```

Expected output:
```text
Status: completed
Result: [{'title': 'EvalOS Documentation', 'status': 'active'}]
```

## Usage

### In-flight pipeline generation

Evaluate and selectively repair text using the core Python `Pipeline`:

```python
import asyncio
from evalos import Pipeline

async def main():
    pipeline = Pipeline(
        model="gpt-4o-mini",
        repair_strategy="selective",
        max_repairs=2,
    )

    response = await pipeline.generate(
        query="Summarize cluster uptime.",
        optimize_for=["clarity", "factuality"],
        retrieved_documents=[
            {"id": "doc-1", "text": "Cluster uptime reached 99.95% during Q3."}
        ],
    )

    print("Output:", response.text)
    print("Repairs applied:", response.metrics.repairs)
    print("Quality score:", response.metrics.weighted_quality_score)
    print("Rollback count:", response.metrics.rollback_count)

asyncio.run(main())
```

### OpenAI-compatible proxy gateway

Start the proxy server:

```bash
uvicorn evalos.api.app:app --host 127.0.0.1 --port 8000
```

Send a completion request using `curl`:

```bash
curl http://127.0.0.1:8000/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "llama3:latest",
    "messages": [
      {"role": "user", "content": "Summarize cluster uptime."}
    ],
    "optimize_for": ["clarity"]
  }'
```

Response headers return reliability metadata:
- `X-EvalOS-Repairs`: Number of section repairs attempted.
- `X-EvalOS-Quality-Score`: Final weighted quality score.
- `X-EvalOS-Rollback-Count`: Number of reverted repairs.
- `X-EvalOS-Invariants-Verified`: Invariant verification status.

### Real-time token streaming

Stream generation events through the pipeline:

```python
import asyncio
from evalos import Pipeline

async def main():
    pipeline = Pipeline(model="gpt-4o-mini")
    async for event in pipeline.stream(query="Explain self-attention.", optimize_for=["clarity"]):
        if event.type == "text":
            print(event.data, end="", flush=True)

asyncio.run(main())
```

## How it works

```mermaid
flowchart TD
    Client["Client / OpenAI SDK"] --> Gateway["EvalOS Proxy / Pipeline"]
    Gateway --> Generate["Base LLM Generation"]
    Generate --> Grounding["Deterministic Grounding Verifier"]
    Grounding --> Evaluator["Multi-Criterion Evaluator"]
    Evaluator -->|All criteria pass| Output["Client Response"]
    Evaluator -->|Criteria fail| Repair["Selective Section Repair"]
    Repair --> Invariants["Rollback Invariant Checker"]
    Invariants -->|Accepted| Output
    Invariants -->|Hard violation or score drop| Revert["Revert to Pre-Repair Text"]
    Revert --> Output
```

Incoming requests route through the pipeline or reverse proxy. The model generates an initial candidate response, which the deterministic grounding engine evaluates for factual contradictions, numeric deviations, and ungrounded entities. If criteria fail, the repair engine segments the response and rewrites only the defective section. The invariant checker inspects the revision: if any hard invariant fails or quality drops, the change rolls back to the previous safe baseline before returning to the user.

## Benchmarks

EvalOS provides a benchmark CLI to evaluate generation strategies across standard datasets:

```bash
# Run benchmark across vanilla, retry, best-of-n, and evalos strategies
evalos-bench run --model llama3:latest --provider litellm --output-dir benchmarks/reports

# Render comparative charts (requires evalos[bench])
evalos-bench run --model llama3:latest --charts --output-dir benchmarks/reports
```

Fixture sets are located in [`benchmarks/fixtures/`](benchmarks/fixtures/). Reports export to JSON, CSV, and summary Markdown files. For details on benchmark architecture, see [docs/benchmarks.md](docs/benchmarks.md).

## Limitations and roadmap

### Current limitations
- **Sentence-level boundary targeting**: Selective repairs operate on delineated section boundaries; heavily entangled whole-paragraph hallucinations may require multiple repair passes or full regeneration.
- **Rule-based grounding scope**: Deterministic grounding focuses on lexical support, numeric values, and entity overlap. Nuanced semantic entailment requires model-based criteria.
- **Latency overhead**: In-flight evaluation and repair add execution time compared to direct unverified generation.

### Roadmap
- Web dashboard integration for real-time trace inspection and diff visualization.
- Redis-backed distributed store for cross-worker adaptive threshold memory.
- Multi-turn conversation state persistence across complex agent tool topologies.

## Development

Run the test suite with `pytest`:

```bash
# Run unit and integration tests
uv run pytest
```

<details>
<summary>View test suite output</summary>

```text
============================= test session starts =============================
platform win32 -- Python 3.13.7, pytest-9.0.3, pluggy-1.6.0
rootdir: C:\EVALOS
configfile: pyproject.toml
testpaths: tests

tests\test_adaptive_thresholds_correction.py ..............              [ 11%]
tests\test_agent_supervision.py ...........                              [ 20%]
tests\test_benchmark_execution.py ..........                             [ 28%]
tests\test_citation.py ............                                      [ 38%]
tests\test_grounding_verification.py ...............                     [ 50%]
tests\test_integration_adaptive_memory.py .........                      [ 58%]
tests\test_integration_reliability_engine.py .                           [ 59%]
tests\test_memory.py .                                                   [ 59%]
tests\test_observability.py ..                                           [ 61%]
tests\test_openai_proxy.py ...                                           [ 63%]
tests\test_packaging.py ....                                             [ 67%]
tests\test_pipeline.py ..                                                [ 68%]
tests\test_rollback_protection.py ............                           [ 78%]
tests\test_schema_governance.py ..........                               [ 86%]
tests\test_selective_repair.py ................                          [100%]

============================= 122 passed in 6.48s =============================
```
</details>

Additional documentation is available in [`docs/`](docs/) and [`EVALOS_ASSESSMENT/`](EVALOS_ASSESSMENT/).

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE) for details.
