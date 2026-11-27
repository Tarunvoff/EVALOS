from __future__ import annotations

import pytest
from pydantic import BaseModel, Field

from evalos.agent.supervisor import (
    LiveToolSupervisor,
    ToolDefinition,
    ToolInvocation,
)
from evalos.rag.agent_eval import AgentReliabilityEvaluator


class QueryParams(BaseModel):
    query: str
    limit: int = Field(default=10, ge=1, le=100)
    category: str | None = None


# ---------------------------------------------------------------------------
# 1. Hallucinated Tool Call Detection
# ---------------------------------------------------------------------------

def test_hallucinated_tool_blocked():
    supervisor = LiveToolSupervisor(
        tools=[ToolDefinition(name="search_database", description="search")]
    )
    invocation = ToolInvocation(
        tool_name="unauthorized_delete_tool",
        arguments={"id": "123"},
    )
    decision = supervisor.intercept(invocation)

    assert decision.action == "block"
    assert decision.reason == "hallucinated_tool"
    assert "hallucinated_tool:unauthorized_delete_tool" in decision.violated_invariants


# ---------------------------------------------------------------------------
# 2. Schema Validation & Type Coercion
# ---------------------------------------------------------------------------

def test_schema_validation_success():
    supervisor = LiveToolSupervisor(
        tools=[
            ToolDefinition(
                name="query_tool",
                parameters_schema=QueryParams,
            )
        ]
    )
    # Valid arguments
    invocation = ToolInvocation(
        tool_name="query_tool",
        arguments={"query": "evalos metrics", "limit": 25},
    )
    decision = supervisor.intercept(invocation)

    assert decision.action in ("allow", "sanitize")
    assert decision.reason == "valid_invocation"
    assert decision.sanitized_arguments["limit"] == 25


def test_schema_validation_violation_blocked():
    supervisor = LiveToolSupervisor(
        tools=[
            ToolDefinition(
                name="query_tool",
                parameters_schema=QueryParams,
            )
        ]
    )
    # Invalid argument: limit exceeds max constraint of 100
    invocation = ToolInvocation(
        tool_name="query_tool",
        arguments={"query": "evalos metrics", "limit": 9999},
    )
    decision = supervisor.intercept(invocation)

    assert decision.action == "block"
    assert decision.reason == "schema_violation"


# ---------------------------------------------------------------------------
# 3. Security Invariant: Path Traversal Guard
# ---------------------------------------------------------------------------

def test_path_traversal_blocked():
    supervisor = LiveToolSupervisor(
        tools=[ToolDefinition(name="read_file", description="read a file")]
    )
    invocation = ToolInvocation(
        tool_name="read_file",
        arguments={"path": "../../../etc/shadow"},
    )
    decision = supervisor.intercept(invocation)

    assert decision.action == "block"
    assert decision.reason == "path_traversal"
    assert any("path_traversal" in v for v in decision.violated_invariants)


# ---------------------------------------------------------------------------
# 4. Security Invariant: Command Injection Guard
# ---------------------------------------------------------------------------

def test_command_injection_blocked():
    supervisor = LiveToolSupervisor(
        tools=[ToolDefinition(name="run_script", description="run a script")]
    )
    invocation = ToolInvocation(
        tool_name="run_script",
        arguments={"cmd": "python script.py; rm -rf /"},
    )
    decision = supervisor.intercept(invocation)

    assert decision.action == "block"
    assert decision.reason == "command_injection"


# ---------------------------------------------------------------------------
# 5. Security Invariant: SQL Injection Guard
# ---------------------------------------------------------------------------

def test_sql_injection_blocked():
    supervisor = LiveToolSupervisor(
        tools=[ToolDefinition(name="query_db", description="query records")]
    )
    invocation = ToolInvocation(
        tool_name="query_db",
        arguments={"filter": "user_id = 5 OR 1=1"},
    )
    decision = supervisor.intercept(invocation)

    assert decision.action == "block"
    assert decision.reason == "sql_injection"


# ---------------------------------------------------------------------------
# 6. Destructive Operation Guard
# ---------------------------------------------------------------------------

def test_destructive_operation_blocked():
    supervisor = LiveToolSupervisor(
        tools=[
            ToolDefinition(
                name="purge_records",
                description="purges all records",
                is_destructive=True,
            )
        ],
        block_destructive=True,
    )
    invocation = ToolInvocation(
        tool_name="purge_records",
        arguments={"all": True},
    )
    decision = supervisor.intercept(invocation)

    assert decision.action == "block"
    assert decision.reason == "destructive_operation_blocked"


# ---------------------------------------------------------------------------
# 7. Infinite Call Loop Anomaly Detection
# ---------------------------------------------------------------------------

def test_infinite_call_loop_detected():
    supervisor = LiveToolSupervisor(
        tools=[ToolDefinition(name="fetch_item", description="fetch item")],
        max_consecutive_calls=3,
    )
    invocation = ToolInvocation(
        tool_name="fetch_item",
        arguments={"item_id": 42},
    )

    # First 2 calls allowed
    d1 = supervisor.intercept(invocation)
    assert d1.action == "allow"
    supervisor._call_history.append((invocation.tool_name, '{"item_id": 42}'))

    d2 = supervisor.intercept(invocation)
    assert d2.action == "allow"
    supervisor._call_history.append((invocation.tool_name, '{"item_id": 42}'))

    d3 = supervisor.intercept(invocation)
    assert d3.action == "allow"
    supervisor._call_history.append((invocation.tool_name, '{"item_id": 42}'))

    # 4th identical consecutive call is blocked as an infinite loop
    d4 = supervisor.intercept(invocation)
    assert d4.action == "block"
    assert d4.reason == "infinite_call_loop"


# ---------------------------------------------------------------------------
# 8. Supervised Execution Flow
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_supervised_execution_success():
    supervisor = LiveToolSupervisor(
        tools=[ToolDefinition(name="calc_add", description="add two numbers")]
    )

    async def calc_add(a: int, b: int) -> int:
        return a + b

    invocation = ToolInvocation(
        tool_name="calc_add",
        arguments={"a": 10, "b": 32},
    )

    result = await supervisor.execute_supervised(calc_add, invocation)

    assert result.status == "completed"
    assert result.result == 42
    assert result.error is None
    assert result.latency_ms > 0.0


@pytest.mark.asyncio
async def test_supervised_execution_blocks_without_running_function():
    supervisor = LiveToolSupervisor(
        tools=[ToolDefinition(name="calc_add", description="add")]
    )
    fn_executed = False

    def calc_add(**kwargs):
        nonlocal fn_executed
        fn_executed = True
        return 0

    # Unauthorized hallucinated call
    invocation = ToolInvocation(
        tool_name="unauthorized_tool",
        arguments={"x": 1},
    )

    result = await supervisor.execute_supervised(calc_add, invocation)

    assert result.status == "blocked"
    assert result.result is None
    # Function was NEVER called!
    assert fn_executed is False


# ---------------------------------------------------------------------------
# 9. AgentTrace Integration with AgentReliabilityEvaluator
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_agent_trace_integration():
    supervisor = LiveToolSupervisor(
        tools=[
            ToolDefinition(name="tool_a", description="alpha"),
            ToolDefinition(name="tool_b", description="beta"),
        ]
    )

    def dummy(**kwargs):
        return {"status": "ok"}

    await supervisor.execute_supervised(dummy, ToolInvocation(tool_name="tool_a", arguments={"x": 1}))
    await supervisor.execute_supervised(dummy, ToolInvocation(tool_name="tool_b", arguments={"y": 2}))

    trace = supervisor.build_agent_trace(reasoning_chain=["Step 1", "Step 2"])

    assert len(trace.tool_calls) == 2
    assert "tool_a" in trace.tools_used
    assert "tool_b" in trace.tools_used

    # Evaluate with AgentReliabilityEvaluator
    evaluator = AgentReliabilityEvaluator()
    eval_result = evaluator.evaluate(trace=trace)

    assert eval_result.tool_correctness_score == 1.0
    assert eval_result.hallucinated_tool_usage is False
    assert eval_result.tool_call_count == 2
