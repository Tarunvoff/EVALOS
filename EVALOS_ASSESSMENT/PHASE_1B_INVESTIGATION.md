# EVALOS: Phase 1B Citation Evaluation Investigation Report

**Date:** November 2026  
**Auditor / Engineer:** Senior Python RAG Infrastructure Engineer  
**Task:** Phase 1B — Citation Evaluation Bug Fix & Regression Locking  

---

## 1. Executive Investigation Summary

In Phase 1B, we conducted a rigorous inspection of the EVALOS RAG subsystem to resolve the reported defect:
`AttributeError: 'ClaimSupport' object has no attribute 'claim_id'`
occurring inside `src/evalos/rag/citation.py`.

Our investigation confirmed the root cause, mapped the complete data contract across claim extraction, canonicalization, grounding evaluation, and citation validation, and established the precise identifier semantics required for stable runtime operation.

---

## 2. Data Contract Analysis

### 2.1 The `ClaimSupport` Model (`src/evalos/rag/grounding.py`)

The actual definition of `ClaimSupport` is:
```python
class ClaimSupport(BaseModel):
    schema_version: str = SCHEMA_VERSION
    canonical_claim_id: str
    external_claim_id: str
    claim: str
    support_score: float
    doc_id: str | None = None
    support_type: str
    reason: str | None = None
```
**Verification finding:** `ClaimSupport` has **no** attribute named `claim_id`. It strictly defines `canonical_claim_id: str` and `external_claim_id: str`.

### 2.2 The `CitationMapping` Model (`src/evalos/rag/retriever.py`)

```python
class CitationMapping(BaseModel):
    schema_version: str = SCHEMA_VERSION
    claim_id: str
    doc_id: str
    span: CitationSpan
    text: str
    provenance: Provenance | None = None
```
**Verification finding:** `CitationMapping` (representing citations emitted by an LLM, RAG retriever, or supplied in user payloads) uses `claim_id: str`. This identifier may reference either an original external claim identifier (e.g., `"claim_1"`) or a canonical claim hash identifier (e.g., `"c_48f9..."`).

### 2.3 The Call Site and Defect in `CitationEvaluator` (`src/evalos/rag/citation.py`)

In `CitationEvaluator.evaluate()`:
```python
# Lines 52-62 prior to fix:
supported_claims = grounding.supported_claims + grounding.partial_claims
for support in supported_claims:
    if support.claim_id not in mapping_lookup:
        missing.append(
            CitationIssue(
                claim_id=support.claim_id,
                claim=support.claim,
                reason="missing",
            )
        )
```

**Reproduction Analysis:**
Whenever `grounding.supported_claims` or `grounding.partial_claims` contains at least one item, iterating over `support` and evaluating `support.claim_id` raises:
```
AttributeError: 'ClaimSupport' object has no attribute 'claim_id'
```
The reason existing tests never triggered this error prior to Phase 1B is that tests in `tests/test_schema_governance.py` only exercised `validate_citations` (schema format validation) and canonical determinism, while tests with non-empty `grounding.supported_claims` had not yet been codified into an automated regression suite.

---

## 3. Claim Identifier Semantics: Canonical vs. External

The EVALOS RAG pipeline introduces dual-identity semantics for claims:

| Field | Origin | Purpose | Stability |
|---|---|---|---|
| `external_claim_id` | User input / initial claim extraction (`"claim_1"`, `"claim_2"`) | Human-readable tracking and client payload compatibility. | Stable within single prompt context. |
| `canonical_claim_id` | Deterministic SHA256 hashing across claim text and sorted keys (`canonicalize_claims`) | Deduplication, cross-run memory alignment, and drift-resilient telemetry. | Deterministic and stable across sessions. |

### Semantic Resolution in Citation Validation:
1. Citations generated upstream can match *either* `external_claim_id` or `canonical_claim_id`.
2. A supported claim is considered cited if `support.external_claim_id in mapping_lookup` OR `support.canonical_claim_id in mapping_lookup`.
3. In `claim_lookup`, both IDs must map to `support.claim` so that downstream text support scoring (`_support_score(claim_text, doc_text)`) resolves regardless of which identifier form was passed in the citation.
4. When reporting a missing citation issue, the identifier reported must default to `support.external_claim_id or support.canonical_claim_id` to provide clear feedback to the caller.

---

## 4. Scope Assessment & Guardrails

- **Allowed modifications:** `src/evalos/rag/citation.py`, `tests/test_citation.py`, and assessment documentation.
- **Strictly preserved:** `src/evalos/rag/grounding.py`, `pipeline.py`, `repair.py`, `memory.py`, backend APIs, frontend, and dependencies.
- **Interface impact:** Zero breaking changes. `CitationEvaluator.evaluate()` maintains identical method signature, arguments, and return type (`CitationResult`).

