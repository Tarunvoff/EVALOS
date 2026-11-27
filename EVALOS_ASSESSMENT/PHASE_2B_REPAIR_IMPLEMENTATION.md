# Phase 2B: Selective Repair Implementation

## 1. Modifications Summary

The implementation was applied across three core components:
1. `src/evalos/repair.py`: Core deterministic section splicer, citation retention, and repair engine.
2. `src/evalos/rag/repair_rag.py`: Safe RAG sentence removal and citation appending without document-wide whitespace collapse.
3. `src/evalos/types.py`: Extended `RepairDelta` with optional character offsets `(start, end)`.

---

## 2. Detailed Technical Changes

### A. Deterministic Section Splicing (`src/evalos/repair.py`)
- **`DeterministicSectionSplicer`**:
  - Validates section alignment against `original_text[s.start:s.end] == s.text`.
  - When offsets are valid, iterates through sorted sections and copies inter-section delimiters byte-for-byte (`original_text[cursor:s.start]`).
  - Inserts revised text for targeted sections and byte-for-byte original text for untouched sections.
  - Recalculates new `start` and `end` offsets linearly.
  - Preserves trailing text after the final section.
  - Includes a delimiter-preserving fallback for synthetic or unaligned section models.
- **`preserve_section_citations()`**:
  - Regex `r"\[(?:doc:)?[\w\-]+\]|\[\d+\]"` extracts all citations from original section text.
  - Automatically appends omitted citations to the end of the revised sentence/section.
- **Strict Locking Enforcement**:
  - `DeterministicSectionSplicer.splice` checks `locked_sections` and rejects any delta targeting a locked section.
- **Deduplication**:
  - First valid delta per `section_id` is applied; subsequent conflicting deltas for the same section are discarded.
- **`apply_deterministic_repair()`**:
  - High-level public entry point returning `(repaired_text, applied_deltas, updated_sections)`.
- **`_apply_deltas()`**:
  - Retained for backward compatibility, delegating directly to `DeterministicSectionSplicer`.

### B. Formatting Preservation in RAG Repair (`src/evalos/rag/repair_rag.py`)
- Replaced global `_normalize_spaces()` in `_remove_sentence()` with localized span slicing:
  ```python
  def _remove_sentence(text: str, sentence: str) -> str:
      if not sentence or sentence not in text:
          return text
      idx = text.find(sentence)
      if idx == -1:
          return text
      before = text[:idx]
      after = text[idx + len(sentence):]
      if before.endswith(" ") and after.startswith(" "):
          after = after.lstrip(" ")
      elif after.startswith("\n") and before.endswith("\n"):
          after = after[1:]
      return (before + after).strip()
  ```
- This prevents stripping paragraphs, markdown lists, or newlines across the document.
