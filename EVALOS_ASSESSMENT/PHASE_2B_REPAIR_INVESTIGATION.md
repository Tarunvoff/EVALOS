# Phase 2B: Selective Repair Investigation

## 1. Executive Summary

Phase 2B investigated the selective response repair architecture within `src/evalos/repair.py` and its companion RAG repair engine in `src/evalos/rag/repair_rag.py`. 

The core thesis of EvalOS is that selective repair is significantly more token-efficient, faster, and more controllable than naive full-response regeneration ("retry" or "best-of-N"). However, our investigation identified several critical vulnerabilities in the legacy repair implementation:
1. **Unenforced Section Locking in Delta Application**: While `RepairEngine._build_prompt()` instructed the LLM not to touch sections listed in `locked_sections`, `_apply_deltas()` had no locking checks. Any LLM proposal targeting a locked section was blindly applied.
2. **Fragile Reassembly & Formatting Loss**: Legacy `_apply_deltas()` reconstructed text using hardcoded `"\n\n".join(ordered)`, which stripped inter-section formatting, custom spacing, or indentation present in the original output.
3. **Destructive Sentence Removal in RAG Repair**: In `src/evalos/rag/repair_rag.py`, `_remove_sentence` piped updated text through `_normalize_spaces()`, which ran `re.sub(r"\s+", " ", text).strip()`. This collapsed all paragraphs, newlines, and bullet structures in the entire document into a single flattened line.
4. **Citation Stripping**: When revising a section to improve clarity or factuality, LLMs frequently dropped embedded citation tags (e.g. `[doc:1]`, `[2]`). The repair engine lacked any citation preservation invariant.
5. **No Recalculation of Character Offsets**: When text lengths expanded or shrank during repair, downstream section `start` and `end` offsets were left stale or omitted.
6. **Conflict Vulnerability**: Conflicting or duplicate repair deltas for the same section were not resolved deterministically.

---

## 2. Legacy Failure Analysis

### A. Section Locking Bypass
```python
def _apply_deltas(sections: list[Section], deltas: list[RepairDelta]) -> str:
    updated = {section.id: section.text for section in sections}
    for delta in deltas:
        if delta.section_id in updated:
            updated[delta.section_id] = delta.revised_text
    ordered = [updated[section.id] for section in sections]
    return "\n\n".join(ordered)
```
Notice that `_apply_deltas` did not accept `locked_sections`. If section `s2` had been stabilized and locked in attempt 1, an LLM hallucinatory delta in attempt 2 targeting `s2` would overwrite it unconditionally.

### B. Global Formatting Collapse in RAG Repair
In `src/evalos/rag/repair_rag.py`:
```python
def _remove_sentence(text: str, sentence: str) -> str:
    pattern = re.escape(sentence)
    updated = re.sub(rf"\s*{pattern}\s*", " ", text, count=1)
    return _normalize_spaces(updated)  # <-- Collapsed entire document to 1 line!
```

---

## 3. Structural Requirements for Phase 2B

To establish deterministic, production-grade selective repair:
1. Enforce strict mathematical section locking at the reassembly level.
2. Preserve unaffected sections and inter-section delimiters byte-for-byte.
3. Automatically detect and preserve citation markers present in original text spans.
4. Linearly recalculate section start/end offsets after edits.
5. Provide safe fallbacks so invalid repairs or provider errors never corrupt the user's original response.
