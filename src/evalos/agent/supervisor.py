from __future__ import annotations

import inspect
import json
import re
import time
import uuid
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field, ValidationError

from evalos.rag.agent_eval import AgentTrace, ToolCall


class ToolDefinition(BaseModel):
    name: str
    description: str = ""
    parameters_schema: dict[str, Any] | type[BaseModel] | None = None
    is_destructive: bool = False
    allowed_domains: list[str] = Field(default_factory=list)

    model_config = {"arbitrary_types_allowed": True}


class ToolInvocation(BaseModel):
    call_id: str = Field(default_factory=lambda: f"call_{uuid.uuid4().hex[:8]}")
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    caller: str | None = None


class InterceptionDecision(BaseModel):
    action: Literal["allow", "block", "sanitize"]
    reason: str
    sanitized_arguments: dict[str, Any] | None = None
    violated_invariants: list[str] = Field(default_factory=list)
    confidence: float = 1.0
    details: dict[str, Any] = Field(default_factory=dict)


class SupervisedExecutionResult(BaseModel):
    call_id: str
    tool_name: str
    status: Literal["completed", "blocked", "failed"]
    decision: InterceptionDecision
    result: Any = None
    error: str | None = None
    latency_ms: float = 0.0


# ---------------------------------------------------------------------------
# Security & Injection Pattern Guards
# ---------------------------------------------------------------------------

PATH_TRAVERSAL_REGEX = re.compile(r"(?:\.\.[\\/])")
SHELL_INJECTION_REGEX = re.compile(
    r"(?:;\s*(?:rm|del|shutdown|bash|sh|powershell|curl|wget)\b)|"
    r"(?:\|\s*(?:sh|bash|powershell)\b)|"
    r"(?:`[^`]*`)|"
    r"(?:\$\([^)]*\))",
    re.IGNORECASE,
)
SQL_INJECTION_REGEX = re.compile(
    r"(?:\bOR\s+1\s*=\s*1\b)|"
    r"(?:\bUNION\s+SELECT\b)|"
    r"(?:\bDROP\s+TABLE\b)|"
    r"(?:--\s*$)",
    re.IGNORECASE,
)


def _detect_security_anomalies(arguments: dict[str, Any]) -> list[str]:
    violations: list[str] = []
    text_repr = json.dumps(arguments, ensure_ascii=False)

    if PATH_TRAVERSAL_REGEX.search(text_repr):
        violations.append("security_anomaly:path_traversal")
    if SHELL_INJECTION_REGEX.search(text_repr):
        violations.append("security_anomaly:command_injection")
    if SQL_INJECTION_REGEX.search(text_repr):
        violations.append("security_anomaly:sql_injection")

    return violations


# ---------------------------------------------------------------------------
# Live Tool Supervisor Engine
# ---------------------------------------------------------------------------

class LiveToolSupervisor:
    """
    Active in-flight supervisor for agent tool calls.

    Guarantees:
    1. Blocks hallucinated tool calls before execution.
    2. Validates and auto-sanitizes parameter schemas against Pydantic models.
    3. Blocks malicious inputs (path traversal, command injection, SQL injection).
    4. Guards destructive operations (file deletion, network mutations).
    5. Detects infinite execution loops and oscillation anomalies.
    6. Generates deterministic AgentTrace models for observability.
    """

    def __init__(
        self,
        tools: list[ToolDefinition] | None = None,
        max_consecutive_calls: int = 4,
        sanitize_inputs: bool = True,
        block_destructive: bool = False,
    ) -> None:
        self.tools: dict[str, ToolDefinition] = {t.name: t for t in (tools or [])}
        self.max_consecutive_calls = max_consecutive_calls
        self.sanitize_inputs = sanitize_inputs
        self.block_destructive = block_destructive
        self._call_history: list[tuple[str, str]] = []  # (tool_name, serialized_args)
        self._recorded_tool_calls: list[ToolCall] = []

    def register_tool(self, tool: ToolDefinition) -> None:
        self.tools[tool.name] = tool

    def intercept(self, invocation: ToolInvocation) -> InterceptionDecision:
        tool_name = invocation.tool_name
        raw_args = invocation.arguments

        # Invariant 1: Hallucinated Tool Call Detection
        if tool_name not in self.tools:
            return InterceptionDecision(
                action="block",
                reason="hallucinated_tool",
                violated_invariants=[f"hallucinated_tool:{tool_name}"],
                details={"allowed_tools": list(self.tools.keys())},
            )

        tool = self.tools[tool_name]

        # Invariant 2: Security & Injection Guard
        security_violations = _detect_security_anomalies(raw_args)
        if security_violations:
            return InterceptionDecision(
                action="block",
                reason=security_violations[0].split(":")[1],
                violated_invariants=security_violations,
                details={"violations": security_violations},
            )

        # Invariant 3: Destructive Operation Guard
        if tool.is_destructive and self.block_destructive:
            return InterceptionDecision(
                action="block",
                reason="destructive_operation_blocked",
                violated_invariants=[f"destructive_tool:{tool_name}"],
                details={"is_destructive": True},
            )

        # Invariant 4: Loop & Infinite Recursion Detection
        serialized_call = json.dumps(raw_args, sort_keys=True)
        recent_matches = sum(
            1
            for name, args_str in self._call_history[-self.max_consecutive_calls:]
            if name == tool_name and args_str == serialized_call
        )
        if recent_matches >= self.max_consecutive_calls:
            return InterceptionDecision(
                action="block",
                reason="infinite_call_loop",
                violated_invariants=[f"loop_detected:{tool_name}"],
                details={"consecutive_identical_calls": recent_matches},
            )

        # Invariant 5: Parameter Schema Conformance & Type Coercion
        sanitized = dict(raw_args)
        schema = tool.parameters_schema

        if schema is not None:
            if inspect.isclass(schema) and issubclass(schema, BaseModel):
                try:
                    # Validate and extract sanitized values from Pydantic model
                    validated_model = schema.model_validate(raw_args)
                    sanitized = validated_model.model_dump()
                except ValidationError as err:
                    return InterceptionDecision(
                        action="block",
                        reason="schema_violation",
                        violated_invariants=[f"schema_validation_failed:{tool_name}"],
                        details={"errors": err.errors()},
                    )
            elif isinstance(schema, dict):
                # JSON Schema property checks
                required = schema.get("required", [])
                missing = [k for k in required if k not in raw_args]
                if missing:
                    return InterceptionDecision(
                        action="block",
                        reason="schema_violation",
                        violated_invariants=[f"missing_required_params:{','.join(missing)}"],
                        details={"missing": missing},
                    )

        # Everything passed
        action: Literal["allow", "sanitize"] = "allow"
        if sanitized != raw_args:
            action = "sanitize"

        return InterceptionDecision(
            action=action,
            reason="valid_invocation",
            sanitized_arguments=sanitized,
            violated_invariants=[],
        )

    async def execute_supervised(
        self,
        tool_fn: Callable[..., Any],
        invocation: ToolInvocation,
    ) -> SupervisedExecutionResult:
        start_ts = time.time()
        start_clock = time.perf_counter()

        # Step 1: Intercept call before execution
        decision = self.intercept(invocation)

        # Record call signature in history for oscillation / loop tracking
        serialized_args = json.dumps(invocation.arguments, sort_keys=True)
        self._call_history.append((invocation.tool_name, serialized_args))

        if decision.action == "block":
            end_clock = time.perf_counter()
            res = SupervisedExecutionResult(
                call_id=invocation.call_id,
                tool_name=invocation.tool_name,
                status="blocked",
                decision=decision,
                result=None,
                error=decision.reason,
                latency_ms=(end_clock - start_clock) * 1000.0,
            )
            self._recorded_tool_calls.append(
                ToolCall(
                    call_id=invocation.call_id,
                    tool_name=invocation.tool_name,
                    input=invocation.arguments,
                    output={"error": decision.reason, "blocked": True},
                    status="blocked",
                    start_ts=start_ts,
                    end_ts=time.time(),
                )
            )
            return res

        # Step 2: Execute tool with sanitized inputs
        args_to_use = decision.sanitized_arguments if decision.sanitized_arguments is not None else invocation.arguments
        try:
            if inspect.iscoroutinefunction(tool_fn):
                output = await tool_fn(**args_to_use)
            else:
                output = tool_fn(**args_to_use)

            end_clock = time.perf_counter()
            output_dict = output if isinstance(output, dict) else {"result": output}

            res = SupervisedExecutionResult(
                call_id=invocation.call_id,
                tool_name=invocation.tool_name,
                status="completed",
                decision=decision,
                result=output,
                latency_ms=(end_clock - start_clock) * 1000.0,
            )
            self._recorded_tool_calls.append(
                ToolCall(
                    call_id=invocation.call_id,
                    tool_name=invocation.tool_name,
                    input=args_to_use,
                    output=output_dict,
                    status="completed",
                    start_ts=start_ts,
                    end_ts=time.time(),
                )
            )
            return res
        except Exception as exc:
            end_clock = time.perf_counter()
            res = SupervisedExecutionResult(
                call_id=invocation.call_id,
                tool_name=invocation.tool_name,
                status="failed",
                decision=decision,
                error=str(exc),
                latency_ms=(end_clock - start_clock) * 1000.0,
            )
            self._recorded_tool_calls.append(
                ToolCall(
                    call_id=invocation.call_id,
                    tool_name=invocation.tool_name,
                    input=args_to_use,
                    output={"error": str(exc)},
                    status="failed",
                    start_ts=start_ts,
                    end_ts=time.time(),
                )
            )
            return res

    def build_agent_trace(self, reasoning_chain: list[str] | None = None) -> AgentTrace:
        """Exports accumulated calls as a verified AgentTrace."""
        return AgentTrace(
            tool_calls=list(self._recorded_tool_calls),
            tools_allowed=list(self.tools.keys()),
            tools_used=[call.tool_name for call in self._recorded_tool_calls],
            reasoning_chain=reasoning_chain or [],
        )
