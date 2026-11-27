# Phase 2A: Grounding Verification Implementation

## 1. Modifications Summary

The implementation was applied to `src/evalos/rag/grounding.py` and backwards-compatible integration was verified with `src/evalos/rag/citation.py`.

### Key Enhancements in `src/evalos/rag/grounding.py`:

1. **Protocol Definition**:
   Added `GroundingVerifier` typing protocol defining the verification signature:
   `verify(self, claim: str, contexts: list[str]) -> tuple[float, str]`.

2. **DeterministicGroundingVerifier**:
   - `_split_sentences(text)`: Segment text into sentence boundaries (`. `, `? `, `! `, `\n`).
   - `_normalize_tokens(text)`: Lowercase, punctuation stripping, and canonical synonym mapping.
   - `_extract_numbers(text)`: Normalized numeric token extraction.
   - `_extract_entities(text)`: Title-cased proper noun extraction.
   - Polarity checking: Inverting score and flagging `contradiction` when antonyms or asymmetric negations are detected.
   - Numeric checking: Flagging `numeric_mismatch` if numbers present in the claim are missing or conflicted in context.
   - Entity checking: Flagging `entity_mismatch` if new proper nouns are introduced in the claim.
   - Sentence-level maximum scoring: Score computed as `len(claim_tokens & sentence_tokens) / len(claim_tokens)`.

3. **Multi-Source Evidence Pooling**:
   In `evaluate()`:
   - Evaluates each claim across all provided context documents.
   - Pools supporting evidence across multiple sources when single documents provide partial support.
   - Detects conflicting sources (one document supports while another directly contradicts).

4. **Preserved Compatibility**:
   - `_support_score(claim, context)` delegates to `DeterministicGroundingVerifier.verify(claim, [context])[0]`, ensuring `CitationEvaluator` in `src/evalos/rag/citation.py` benefits immediately without breaking changes.
   - `GroundingEvaluator` constructor accepts an optional `verifier: GroundingVerifier | None = None`.

---

## 2. Code Inspection & Verification

Diff snippet from `src/evalos/rag/grounding.py`:
```python
class DeterministicGroundingVerifier:
    def verify(self, claim: str, contexts: list[str]) -> tuple[float, str]:
        ...
        # 1. Contradiction & Antonym check
        if claim_has_neg != sent_has_neg:
            return 0.0, "contradiction"
        ...
        # 2. Numeric & Date check
        if claim_nums and not claim_nums.issubset(sent_nums):
            return 0.0, "numeric_mismatch"
        ...
        # 3. Entity check
        if ungrounded_entities:
            return 0.0, "entity_mismatch"
        ...
        return score, "supported" if score >= self.threshold else "partial_support"
```
