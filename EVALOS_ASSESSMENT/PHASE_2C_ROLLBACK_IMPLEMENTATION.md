# Phase 2C: Invariant-Based Rollback Implementation

## 1. Modifications Summary

1. **`src/evalos/invariants.py` (New Module)**:
   - Implemented `RollbackDecision` and `ReliabilityInvariantChecker`.
   - `check_section_integrity()`: Verifies locked sections are unmodified.
   - `check_critical_criteria()`: Detects regressions on criteria with severity in `("critical", "high")`.
   - `check_grounding_invariants()`: Executes `DeterministicGroundingVerifier` across repaired sentences; flags contradictions, numeric discrepancies, and entity hallucinations.
   - `check_citation_invariants()`: Ensures citations in original text are retained in repaired text and citation IDs point to valid retrieved documents.
   - `check_schema_invariants()`: Ensures JSON valid outputs are not corrupted by repair.
   - `evaluate_repair()`: Coordinates all checks into an atomic `RollbackDecision`.

2. **`src/evalos/pipeline.py` Integration**:
   - Initialized `self._invariant_checker = ReliabilityInvariantChecker()`.
   - Replaced scalar score comparison in the selective repair loop with `self._invariant_checker.evaluate_repair()`.
   - Populated `RollbackEvent.violated_invariants` and recorded decision reasons in trace steps.
   - Reverted `current_text` to pre-repair state whenever `action == "rollback"`.

3. **`src/evalos/config.py` Additions**:
   - Added configurable policy flags:
     - `enforce_grounding_invariants: bool = True`
     - `enforce_citation_invariants: bool = True`
     - `enforce_schema_invariants: bool = True`
     - `enforce_critical_criteria: bool = True`
     - `allow_score_degradation: bool = False`

4. **`src/evalos/types.py` & `src/evalos/observability/tracer.py`**:
   - Added `rollback_count: int = 0` to `Metrics`.
   - Added `violated_invariants: list[str]` to `RollbackEvent`.
   - Exported `RollbackDecision`.
