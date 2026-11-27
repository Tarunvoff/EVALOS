# EVALOS: Phase 1B Citation Evaluation Implementation Report

**Date:** November 2026  
**Auditor / Engineer:** Senior Python RAG Infrastructure Engineer  
**Task:** Phase 1B — Citation Evaluation Bug Fix & Regression Locking  

---

## 1. Summary of Changes

The bug in `src/evalos/rag/citation.py` was resolved with a surgical, minimal fix that preserves all data contracts and public interfaces while fully supporting both `canonical_claim_id` and `external_claim_id` semantics.

---

## 2. Code Changes: `src/evalos/rag/citation.py`

### 2.1 Unified Claim Lookup Population
Previously, `claim_lookup` was assigned directly from `claim_map or grounding.claim_map`:
```python
claim_lookup = claim_map or grounding.claim_map
```
If a citation referenced an ID present in `grounding.supported_claims` (or `partial_claims`, `unsupported_claims`) that was not explicitly keyed in `claim_map`, `claim_lookup.get(claim_id)` returned `None`, triggering an `unknown_claim_id` error erroneously.

**Implementation Fix:**
```python
claim_lookup = dict(claim_map or grounding.claim_map)
for support in (
    grounding.supported_claims
    + grounding.partial_claims
    + grounding.unsupported_claims
):
    if support.external_claim_id and support.external_claim_id not in claim_lookup:
        claim_lookup[support.external_claim_id] = support.claim
    if support.canonical_claim_id and support.canonical_claim_id not in claim_lookup:
        claim_lookup[support.canonical_claim_id] = support.claim
```
This guarantees that lookup succeeds regardless of whether the incoming citation references the external or canonical ID.

### 2.2 Dual-ID Resolution for Missing Citations Check
Previously:
```python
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

**Implementation Fix:**
```python
supported_claims = grounding.supported_claims + grounding.partial_claims
for support in supported_claims:
    has_citation = (
        support.external_claim_id in mapping_lookup
        or support.canonical_claim_id in mapping_lookup
    )
    if not has_citation:
        primary_id = support.external_claim_id or support.canonical_claim_id
        missing.append(
            CitationIssue(
                claim_id=primary_id,
                claim=support.claim,
                reason="missing",
            )
        )
```

---

## 3. Regression Test Suite: `tests/test_citation.py`

A dedicated regression suite of 12 tests was implemented in `tests/test_citation.py`:

1. `test_regression_supported_claims_attribute_error`:
   Locks the fix for `AttributeError: 'ClaimSupport' object has no attribute 'claim_id'`. Verifies that evaluating non-empty supported claims executes cleanly and records `CitationIssue(reason="missing")` without exceptions.
2. `test_valid_citation_canonical_claim_id`:
   Verifies that a valid citation matching `canonical_claim_id` yields 100% accuracy and zero missing/incorrect issues.
3. `test_valid_citation_external_claim_id`:
   Verifies that a citation matching `external_claim_id` resolves cleanly and scores 100%.
4. `test_canonical_and_external_differ`:
   Verifies that when `canonical_claim_id` (SHA256 hash) and `external_claim_id` differ, citations pointing to either one resolve and succeed.
5. `test_unsupported_claim_not_reported_as_missing_citation`:
   Confirms unsupported claims (unrelated to supported/partial claims) do not mandate citations and do not cause false `missing` citation issues.
6. `test_unsupported_claim_with_irrelevant_citation`:
   Confirms that if an irrelevant citation is provided for an unsupported claim, it is properly flagged with `reason="irrelevant"` and `reason="no_support"`.
7. `test_empty_claim_collection`:
   Validates boundary case of empty claims and citations (yielding baseline accuracy 1.0 and precision 1.0 with no issues).
8. `test_unknown_claim_id`:
   Validates citation referencing a completely unknown claim ID is recorded as `incorrect` with `reason="unknown_claim_id"`.
9. `test_missing_document_id`:
   Validates citation referencing a non-existent document ID is flagged as `reason="missing_doc"`.
10. `test_span_out_of_bounds`:
    Validates citation spans exceeding document length are flagged as `reason="span_out_of_bounds"`.
11. `test_span_text_mismatch`:
    Validates citation span text not matching actual document substring is flagged as `reason="span_text_mismatch"`.
12. `test_multiple_claims_and_over_cited_detection`:
    Validates multiple claims and citations, correctly flagging references that exceed `max_docs_per_claim` with `reason="over_cited"`.

---

## 4. Preservation of User Work & Scope Compliance

- Untouched files: `src/evalos/pipeline.py`, `src/evalos/repair.py`, `src/evalos/memory.py`, `src/evalos/adaptive_thresholds.py`, `src/evalos/rag/grounding.py`, `apps/`, `pyproject.toml`.
- All existing tests continue to pass without modification.

