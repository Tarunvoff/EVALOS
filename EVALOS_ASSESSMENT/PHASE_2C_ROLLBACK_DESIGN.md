# Phase 2C: Invariant-Based Rollback Design

## 1. Design Objectives

1. **Hard Invariant Veto Power**: Guarantee that quality score improvement alone **never overrides** a hard invariant failure.
2. **Explicit Decision Model (`RollbackDecision`)**: Implement a tri-state decision outcome:
   - `ACCEPT`: All hard invariants passed, and score improved by at least `min_repair_improvement`.
   - `REJECT`: All hard invariants passed, but score improvement was below `min_repair_improvement`. No destructive rollback logged.
   - `ROLLBACK`: One or more hard invariants were violated, or score degraded. State is reverted to pre-repair response, and failure is recorded in memory.
3. **Structured Violation Tracking**: Track all violated invariant codes in `RollbackEvent.violated_invariants` for observability and auditing.
4. **Configurable Policy Enforcement**: Expose explicit toggles in `PipelineConfig` (`enforce_grounding_invariants`, `enforce_citation_invariants`, `enforce_schema_invariants`, `enforce_critical_criteria`, `allow_score_degradation`).

---

## 2. Decision Engine Architecture

```
                       +------------------------------+
                       | Repaired Response & Evaluation|
                       +--------------+---------------+
                                      |
                                      v
                       +------------------------------+
                       | ReliabilityInvariantChecker  |
                       +--------------+---------------+
                                      |
         +----------------------------+----------------------------+
         |                            |                            |
         v                            v                            v
[1. Section Integrity]      [2. Grounding & Facts]       [3. Citation & Schema]
 - Locked section intact?    - Contradiction veto?        - Citations preserved?
 - Content preserved?        - Numeric mismatch veto?     - Valid doc IDs?
                             - Entity mismatch veto?      - Valid JSON syntax?
         |                            |                            |
         +----------------------------+----------------------------+
                                      |
                         Any Hard Violation Detected?
                                      |
                        +-------------+-------------+
                        |                           |
                       YES                         NO
                        |                           |
                        v                           v
              +-------------------+       +-------------------+
              |  Action: ROLLBACK |       | Score Degradation?|
              |  Revert response  |       +---------+---------+
              |  Record in trace  |                 |
              +-------------------+        +--------+--------+
                                           |                 |
                                          YES               NO
                                           |                 |
                                           v                 v
                                  +----------------+  +--------------+
                                  |Action: ROLLBACK|  | Gain >= Min? |
                                  +----------------+  +---+------+---+
                                                          |      |
                                                         YES     NO
                                                          |      |
                                                          v      v
                                                     [ACCEPT] [REJECT]
```

---

## 3. Data Contracts

### `RollbackDecision`
```python
class RollbackDecision(BaseModel):
    action: Literal["accept", "reject", "rollback"]
    reason: str
    score_before: float
    score_after: float
    violated_invariants: list[str] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)
```

### `RollbackEvent` (Observability)
```python
class RollbackEvent(BaseModel):
    attempt: int
    score_before: float
    score_after: float
    timestamp: float
    reason: str | None = None
    violated_invariants: list[str] = Field(default_factory=list)
```
