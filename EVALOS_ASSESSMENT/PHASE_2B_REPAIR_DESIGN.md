# Phase 2B: Selective Repair Design

## 1. Design Objectives

1. **Deterministic Splicing Engine**: Create `DeterministicSectionSplicer` providing collision-free section replacement with byte-for-byte delimiter preservation.
2. **Rigorous Section Locking Invariant**: Guarantee that sections designated in `locked_sections` cannot be mutated under any circumstances.
3. **Citation Retention Invariant**: Detect citation markers (e.g., `[1]`, `[doc:src-1]`) in original section text and guarantee their retention in the revised text.
4. **Dynamic Offset Recalculation**: Recompute precise `(start, end)` offsets for all downstream sections in $O(N)$ linear time without stale offset collisions.
5. **Conflict & Overlap Resolution**: If duplicate or overlapping deltas target the same section, resolve deterministically by applying the first valid delta and discarding duplicates.
6. **Graceful Fallback on Failure**: If any unexpected error occurs, retain the original text and sections without crashing.

---

## 2. Architecture & Data Flow

```
                      +-----------------------------+
                      |   Original Text & Sections  |
                      +--------------+--------------+
                                     |
                                     v
                      +-----------------------------+
                      |   Proposed Repair Deltas    |
                      +--------------+--------------+
                                     |
                                     v
                 +---------------------------------------+
                 |       Deduplication & Locking         |
                 | - Reject delta if section_id locked   |
                 | - Keep first valid delta per section  |
                 | - Reject unknown section IDs          |
                 +-------------------+-------------------+
                                     |
                                     v
                 +---------------------------------------+
                 |       Citation Preservation Check     |
                 | - Extract citations from original     |
                 | - Re-attach if omitted by LLM delta   |
                 +-------------------+-------------------+
                                     |
                                     v
                 +---------------------------------------+
                 |    Deterministic Section Splicer      |
                 | - Byte-for-byte delimiter copy        |
                 | - Linear section text insertion       |
                 | - Recalculate downstream (start, end) |
                 +-------------------+-------------------+
                                     |
                                     v
                 +---------------------------------------+
                 | Repaired Text + Updated Section Models|
                 +---------------------------------------+
```

---

## 3. Invariant Guarantees

- **Invariant 1 (Target Isolation)**: Only the intended failed section is modified.
- **Invariant 2 (Byte-for-Byte Preservation)**: Unaffected sections and their surrounding whitespace/punctuation are copied verbatim.
- **Invariant 3 (Ordering Preservation)**: Sections remain in strict sequential order.
- **Invariant 4 (Citation Guard)**: Any citation token matching `\[(?:doc:)?[\w\-]+\]|\[\d+\]` present in the original section is retained in the revision.
- **Invariant 5 (Trust Region & Edit Distance)**: Spliced text is checked against `max_edit_distance_ratio` to guard against unauthorized full-response rewrites.
- **Invariant 6 (State Integrity)**: Splicing failures safely fall back to original content.
