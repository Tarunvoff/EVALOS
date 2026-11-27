# Phase 5: Agent Runtime Supervision & Live Tool Interception

## 1. Executive Summary

Phase 5 evolved EVALOS from a static, post-hoc JSON trace grader into an **active in-flight agent supervisor**.

Previously, `AgentReliabilityEvaluator` scored an agent's trace only after execution completed. If an autonomous agent hallucinated an unauthorized tool, injected dangerous shell syntax, or fell into an infinite execution loop, the damage was already done.

With Phase 5, the new `LiveToolSupervisor` intercepts tool invocations **before** they execute, enforcing schema validity, security constraints, destructive safeguards, and recursion limits in real time.

---

## 2. In-Flight Tool Supervision Architecture

```
                    +------------------------------------+
                    | Agent Model (Tool Call Generated)  |
                    +-----------------+------------------+
                                      |
                                      v
                        ToolInvocation(tool, args)
                                      |
                                      v
                    +------------------------------------+
                    |       LiveToolSupervisor           |
                    +-----------------+------------------+
                                      |
         +----------------------------+----------------------------+
         |                            |                            |
         v                            v                            v
[1. Hallucination Check]    [2. Security Anomaly Guard]  [3. Schema & Type Guard]
 - Is tool registered?       - Path traversal (../)       - Pydantic validation
 - Unauthorized tool?        - Shell injection (; rm)     - JSON Schema check
                             - SQL injection (1=1)        - Type coercion
         |                            |                            |
         +----------------------------+----------------------------+
                                      |
         +----------------------------+----------------------------+
         |                                                         |
         v                                                         v
[4. Destructive Operation Guard]             [5. Recursion & Loop Anomaly]
 - Is tool destructive?                       - Repeated identical calls?
 - Authorization granted?                     - Infinite oscillation?
         |                                                         |
         +----------------------------+----------------------------+
                                      |
                               Decision Made:
                                      |
                     +----------------+----------------+
                     |                                 |
              Action: "block"                   Action: "allow" / "sanitize"
                     |                                 |
                     v                                 v
        [Execution Aborted Safely]             [Sandboxed Tool Function Run]
        - Returns error dict                   - Latency tracked
        - Function never invoked               - Output captured
                     \                                 /
                      \                               /
                       +--------------+--------------+
                                      |
                                      v
                       +------------------------------+
                       |    Verified AgentTrace       |
                       | (Exported to Reliability UI) |
                       +------------------------------+
```

---

## 3. Core Capabilities Implemented

### A. Pre-Execution Tool Interception
- **`ToolDefinition`**: Declares tool name, description, schema (Pydantic model or JSON Schema), destructive flags, and domain allowances.
- **`ToolInvocation`**: Captures call ID, target tool, and raw arguments.
- **`InterceptionDecision`**: Returns `allow`, `block`, or `sanitize`, accompanied by violation invariant codes and reason strings.

### B. In-Flight Invariant Enforcements
1. **Hallucinated Tool Calls**: Rejects any tool not in the supervisor's registered registry before execution occurs.
2. **Security & Injection Invariants**:
   - Path Traversal: Blocks patterns matching `../` or `..\`.
   - Command Injection: Blocks shell separators and commands (`; rm`, `| sh`, `bash -c`, `powershell`).
   - SQL Injection: Blocks SQL injection sequences (`OR 1=1`, `DROP TABLE`, `UNION SELECT`).
3. **Destructive Operation Guard**: Blocks operations marked with `is_destructive=True` when `block_destructive=True`.
4. **Infinite Call Loop Detection**: Tracks the recent call history and terminates execution loops when identical parameters repeat consecutively beyond `max_consecutive_calls`.
5. **Schema Conformance & Auto-Sanitization**: Validates arguments against Pydantic models with type coercion.

### C. Live Execution & Trace Generation
- `execute_supervised(tool_fn, invocation)`: Intercepts the call, executes safe calls with millisecond timing, and prevents execution if blocked.
- `build_agent_trace()`: Generates a complete `AgentTrace` containing all tool calls, status codes, and outputs for seamless evaluation with `AgentReliabilityEvaluator`.

---

## 4. Verification Results

- **Automated Supervision Tests**: [tests/test_agent_supervision.py](file:///c:/EVALOS/tests/test_agent_supervision.py) (11 tests passing).
- **Full Test Suite**: **122 tests passing with 0 failures and 0 warnings**.
