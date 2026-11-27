# Phase 2A: Grounding Verification Design

## 1. Design Objectives

1. **Deterministic Verification Protocol**: Define a `GroundingVerifier` abstract protocol with a reference implementation (`DeterministicGroundingVerifier`) that can be replaced or extended with semantic or neural verifiers.
2. **Sentence-Level Evidence Localization**: Decompose retrieved contexts into constituent sentences and evaluate evidence against the most relevant local supporting span rather than diluted document-level bags of words.
3. **Polarity & Contradiction Invariants**: Implement rule-based polarity checking and bidirectional antonym detection (e.g., `prohibits` vs `supports`, `increased` vs `decreased`, `enabled` vs `disabled`).
4. **Numeric & Temporal Precision**: Extract numbers, currency values, percentages, and dates from claims and verify that claimed values exist in the context sentence. Numeric conflicts immediately veto support.
5. **Proper Noun / Entity Alignment**: Extract capitalized proper nouns and verify that entities introduced in the claim are present or aliased in the context.
6. **Multi-Source Evidence Pooling**: Support synthesized claims by pooling non-contradictory context documents when evaluating grounding across multiple retrieved sources.
7. **Sub-Millisecond Execution**: Rely on optimized string parsing and set operations to achieve `< 1ms` execution per claim.

---

## 2. Verification Architecture

```
                    +-----------------------+
                    |  Claim & Context(s)   |
                    +-----------+-----------+
                                |
                                v
               +---------------------------------+
               |  Sentence Segmentation & Token  |
               |     Normalization / Stemming    |
               +----------------+----------------+
                                |
        +-----------------------+-----------------------+
        |                       |                       |
        v                       v                       v
+---------------+       +---------------+       +---------------+
|   Polarity    |       |    Numeric    |       |     Named     |
| & Contradict  |       |   Precision   |       |    Entity     |
|   Invariants  |       |  Verification |       |   Alignment   |
+-------+-------+       +-------+-------+       +-------+-------+
        |                       |                       |
        | If Veto               | If Veto               | If Veto
        v                       v                       v
[Score: 0.0,            [Score: 0.0,            [Score: 0.0,
 Reason: contradiction]  Reason: num_mismatch]   Reason: entity_mismatch]
        \                       |                       /
         \                      |                      /
          +---------------------+---------------------+
                                |
                   If All Invariants Pass
                                |
                                v
                +-------------------------------+
                |  Granular Semantic Overlap    |
                |  (Normalized Coverage Score)  |
                +---------------+---------------+
                                |
                                v
                +-------------------------------+
                | Final Grounding Result & Trace|
                +-------------------------------+
```

---

## 3. Data Contracts & Extensions

### `GroundingVerifier` Protocol
```python
class GroundingVerifier(Protocol):
    def verify(self, claim: str, contexts: list[str]) -> tuple[float, str]:
        """Verify claim against contexts, returning (score, reason)."""
        ...
```

### Deterministic Invariants:
- **`ANTONYM_PAIRS`**: Symmetrical dictionary of negation and antonym pairings (`increase/decrease`, `support/prohibit`, `enable/disable`, `online/offline`, `valid/invalid`, `success/failure`).
- **`NEGATION_WORDS`**: Explicit negation tokens (`not`, `never`, `no`, `neither`, `nor`, `cannot`, `barely`, `scarcely`).
- **`SYNONYMS`**: Canonical stem mappings (`automobile -> vehicle`, `manufactured -> produced`, `grew -> increased`).
- **Numeric Verification**: Regex extraction `\b\d+(?:[\.,]\d+)?%?\b` verifying claim numbers form a valid subset of context numbers.
