# Phase 2C: Invariant-Based Rollback Investigation

## 1. Executive Summary

Phase 2C investigated the rollback and repair acceptance mechanisms within `src/evalos/pipeline.py`.

Prior to this phase, rollback decisions were governed solely by a crude scalar comparison:
```python
if new_eval.weighted_score < current_eval.weighted_score:
    # rollback
```
This naive metric check created severe reliability hazards:
1. **Masked Hallucinations & Contradictions**: An LLM repair that improved prose clarity or depth could increase the weighted score from 0.50 to 0.95 while introducing a catastrophic contradiction or numeric hallucination against source documents. The system would unconditionally accept this degraded factual state because the aggregate score was higher.
2. **Citation Stripping Vulnerability**: A repair that smoothed phrasing often omitted citation tags (e.g. `[1]`, `[doc:1]`). Because general evaluator criteria rarely penalize missing bracketed tags without specific RAG evaluators in the loop, the repair was accepted, destroying provenance.
3. **Structured Schema Corruption**: A repair addressing clarity in a JSON or structured output could break JSON syntax while receiving high marks for vocabulary, permanently breaking client parsing.
4. **Unaffected / Locked Section Mutation**: If an LLM proposed deltas modifying sections that had stabilized in previous iterations, no post-repair invariant verified that locked sections remained unmutated.
5. **No Structured Decision Model**: The pipeline only recorded ad-hoc rollback events with strings like `"repair_degraded_score"`, lacking structured classification of `ACCEPT`, `REJECT`, and `ROLLBACK` with specific violated invariant codes.

---

## 2. Invariant Taxonomy

We categorized system invariants into **Hard Invariants** (which veto acceptance unconditionally) and **Quality Optimization Invariants** (which guide acceptance thresholds):

| Invariant Type | Invariant Name | Evaluation Mechanism | Failure Action |
|---|---|---|---|
| **Hard** | `unaffected_section_corruption` | Exact substring/offset match on locked sections | Immediate ROLLBACK |
| **Hard** | `grounding_contradiction_or_mismatch` | `DeterministicGroundingVerifier` polarity/numeric invariants | Immediate ROLLBACK |
| **Hard** | `citation_integrity` | Comparison of original vs repaired citation set | Immediate ROLLBACK |
| **Hard** | `invalid_citation_reference` | Verification against retrieved document IDs | Immediate ROLLBACK |
| **Hard** | `schema_governance` | JSON syntax & empty-payload validation | Immediate ROLLBACK |
| **Hard** | `critical_criteria_regression` | Verification of criteria with severity in `("critical", "high")` | Immediate ROLLBACK |
| **Quality** | `score_degradation` | Comparison of `new_eval.weighted_score` vs `current_eval.weighted_score` | ROLLBACK (configurable) |
| **Quality** | `insufficient_improvement` | Comparison against `min_repair_improvement` | REJECT (No rollback) |

---

## 3. Structural Deficiencies Identified in Pipeline

1. **Re-Evaluation Scope**: The pipeline re-evaluated `new_eval` using `Evaluator`, but completely omitted RAG grounding and citation validation on the repaired text prior to acceptance.
2. **State Mutability**: The pipeline lacked an explicit decision engine before applying state updates to `current_text` and `current_eval`.
