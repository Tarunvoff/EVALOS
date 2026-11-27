# Phase 2A: Grounding Verification Investigation

## 1. Executive Summary

Phase 2A investigated the RAG grounding verification implementation in `src/evalos/rag/grounding.py` and its integration with citation evaluation in `src/evalos/rag/citation.py`. Prior to this phase, grounding evaluation relied on an elementary bag-of-words token overlap (Jaccard similarity). 

Our investigation uncovered critical structural deficiencies in the legacy verifier:
1. **False Positives on Contradictions**: Claims asserting the exact opposite of the context (e.g., "The system prohibits TLS" vs "The system supports TLS") scored >80% overlap because they share nearly every token except the polarity operator.
2. **False Positives on Numeric / Temporal Inaccuracies**: Claims citing incorrect numerical metrics (e.g., "$95 million" vs "$45 million") scored high Jaccard overlap because numerical disparities constitute only single-token differences in long sentences.
3. **Entity Mismatches**: Proper nouns swapped with unmentioned entities were masked by surrounding generic terms.
4. **Coarse Document-Level Scope**: Bag-of-words overlap evaluated across an entire document rather than pinpointing localized sentence-level supporting spans, causing unrelated claims to receive false support credit.
5. **Lack of Multi-Source Aggregation**: Synthesized claims supported by disjoint evidence across multiple retrieved context documents were incorrectly penalized because no cross-document evidence pooling existed.

---

## 2. Legacy Implementation Analysis

In the original `src/evalos/rag/grounding.py`:
```python
def _support_score(self, claim: str, context: str) -> float:
    c_tokens = set(claim.lower().split())
    ctx_tokens = set(context.lower().split())
    if not c_tokens or not ctx_tokens:
        return 0.0
    intersection = c_tokens & ctx_tokens
    union = c_tokens | ctx_tokens
    return len(intersection) / len(union) if union else 0.0
```

### Pathological Failure Modes Verified:

1. **Polarity Blindness**:
   - Claim: `"The server prohibits TLS encryption."`
   - Context: `"The server supports TLS encryption."`
   - Legacy Jaccard: `4 / 6 = 0.67` (Exceeds default 0.60 threshold -> False positive `supported = True`).
2. **Numeric Hallucination**:
   - Claim: `"The revenue in Q3 was $95 million."`
   - Context: `"The revenue in Q3 was $45 million."`
   - Legacy Jaccard: `6 / 8 = 0.75` (Exceeds threshold -> False positive `supported = True`).
3. **Entity Hallucination**:
   - Claim: `"Amazon acquired deep learning lab DeepMind."`
   - Context: `"Google acquired deep learning lab DeepMind."`
   - Legacy Jaccard: `5 / 7 = 0.71` (Exceeds threshold -> False positive `supported = True`).
4. **Context Dilution**:
   - In 1,000-word retrieved contexts, irrelevant claims that shared common domain jargon with the context scored moderate Jaccard overlap despite zero factual relation.

---

## 3. Structural & Architectural Constraints

To preserve backwards compatibility while introducing deterministic rigor:
- `GroundingEvaluator.evaluate(claims, documents)` must continue to return `GroundingResult`.
- `_support_score(claim, context)` must remain available for direct consumers like `CitationEvaluator`.
- The evaluation must remain **strictly deterministic and fast** (< 5ms per claim) without requiring external LLM API calls or heavy local neural models, while allowing pluggable custom verifiers.
- Contradiction, numeric, and entity mismatch reasons must be surfaced directly in the resulting claim metrics.
