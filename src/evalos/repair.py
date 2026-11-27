from __future__ import annotations

import difflib
import json
import re

from pydantic import TypeAdapter

from evalos.config import PipelineConfig
from evalos.errors import RepairError
from evalos.providers.base import BaseProvider
from evalos.types import Criterion, EvaluationResult, RepairDelta, Section
from evalos.utils import extract_json


# ---------------------------------------------------------------------------
# Citation Extraction & Preservation Helpers
# ---------------------------------------------------------------------------

CITATION_REGEX = re.compile(r"\[(?:doc:)?[\w\-]+\]|\[\d+\]")


def extract_citations(text: str) -> list[str]:
    """Extract citation markers such as [1], [doc:1], [doc:src-1]."""
    return CITATION_REGEX.findall(text)


def preserve_section_citations(original_text: str, revised_text: str) -> str:
    """
    Ensures citations present in original_text are not accidentally dropped in revised_text.
    Appends missing citations to the end of revised_text if omitted.
    """
    orig_citations = extract_citations(original_text)
    if not orig_citations:
        return revised_text

    rev_citations = set(extract_citations(revised_text))
    missing = [c for c in orig_citations if c not in rev_citations]
    if not missing:
        return revised_text

    missing_suffix = " ".join(missing)
    cleaned_revised = revised_text.rstrip()
    if cleaned_revised.endswith("."):
        return f"{cleaned_revised[:-1]} {missing_suffix}."
    return f"{cleaned_revised} {missing_suffix}"


# ---------------------------------------------------------------------------
# Deterministic Section Splicer
# ---------------------------------------------------------------------------

class DeterministicSectionSplicer:
    """
    Deterministically splices section deltas into a response text.

    Guarantees:
    1. Only targeted, non-locked sections are modified.
    2. Unaffected sections and inter-section delimiters are preserved byte-for-byte.
    3. Section ordering is strictly preserved.
    4. Valid citations present in the original section are preserved in the repaired text.
    5. Section start and end character offsets are accurately recalculated.
    6. Conflicting or duplicate deltas for the same section are resolved deterministically.
    """

    def __init__(
        self,
        preserve_citations: bool = True,
        strict_locking: bool = True,
    ) -> None:
        self.preserve_citations = preserve_citations
        self.strict_locking = strict_locking

    def splice(
        self,
        original_text: str,
        sections: list[Section],
        deltas: list[RepairDelta],
        locked_sections: set[str] | None = None,
    ) -> tuple[str, list[RepairDelta], list[Section]]:
        if not sections and not original_text:
            return "", [], []
        if not sections and original_text:
            return original_text, [], []

        section_map = {s.id: s for s in sections}
        locked = set(locked_sections) if locked_sections else set()

        # Deterministically filter and deduplicate deltas
        delta_map: dict[str, RepairDelta] = {}
        for delta in deltas:
            if delta.section_id not in section_map:
                continue
            if self.strict_locking and delta.section_id in locked:
                continue
            # First valid delta for a section wins, duplicates ignored
            if delta.section_id not in delta_map:
                delta_map[delta.section_id] = delta

        # If no valid deltas remain, return original response untouched
        if not delta_map:
            return original_text, [], list(sections)

        # Check citation preservation on accepted deltas
        prepared_deltas: dict[str, RepairDelta] = {}
        for sec_id, delta in delta_map.items():
            revised = delta.revised_text
            if self.preserve_citations:
                target_sec = section_map[sec_id]
                revised = preserve_section_citations(target_sec.text, revised)
            prepared_deltas[sec_id] = delta.model_copy(update={"revised_text": revised})

        # Check whether sections have valid character offsets aligned with original_text
        offsets_aligned = True
        for s in sections:
            if s.start < 0 or s.end > len(original_text) or s.start >= s.end:
                offsets_aligned = False
                break
            if original_text[s.start:s.end] != s.text:
                offsets_aligned = False
                break

        reconstructed_chunks: list[str] = []
        updated_sections: list[Section] = []
        applied_deltas: list[RepairDelta] = []
        current_length = 0

        if offsets_aligned:
            # Sort sections by start offset to guarantee linear, collision-free splicing
            sorted_sections = sorted(sections, key=lambda s: s.start)
            cursor = 0

            for s in sorted_sections:
                # 1. Byte-for-byte preservation of delimiter/inter-section content
                delimiter = original_text[cursor:s.start]
                reconstructed_chunks.append(delimiter)
                current_length += len(delimiter)

                # 2. Section text (either revised delta or byte-for-byte original)
                if s.id in prepared_deltas:
                    delta = prepared_deltas[s.id]
                    revised = delta.revised_text
                    sec_start = current_length
                    reconstructed_chunks.append(revised)
                    current_length += len(revised)
                    sec_end = current_length

                    applied_delta = delta.model_copy(update={"start": sec_start, "end": sec_end})
                    applied_deltas.append(applied_delta)
                else:
                    revised = s.text
                    sec_start = current_length
                    reconstructed_chunks.append(revised)
                    current_length += len(revised)
                    sec_end = current_length

                updated_sections.append(
                    Section(id=s.id, text=revised, start=sec_start, end=sec_end)
                )
                cursor = s.end

            # 3. Byte-for-byte trailing text preservation
            if cursor < len(original_text):
                trailing = original_text[cursor:]
                reconstructed_chunks.append(trailing)
                current_length += len(trailing)

            final_text = "".join(reconstructed_chunks)
        else:
            # Fallback for synthetic/unaligned sections: preserve paragraphs and calculate offsets
            cursor = 0
            for i, s in enumerate(sections):
                if i > 0:
                    reconstructed_chunks.append("\n\n")
                    cursor += 2

                if s.id in prepared_deltas:
                    delta = prepared_deltas[s.id]
                    revised = delta.revised_text
                    sec_start = cursor
                    reconstructed_chunks.append(revised)
                    cursor += len(revised)
                    sec_end = cursor

                    applied_delta = delta.model_copy(update={"start": sec_start, "end": sec_end})
                    applied_deltas.append(applied_delta)
                else:
                    revised = s.text
                    sec_start = cursor
                    reconstructed_chunks.append(revised)
                    cursor += len(revised)
                    sec_end = cursor

                updated_sections.append(
                    Section(id=s.id, text=revised, start=sec_start, end=sec_end)
                )

            final_text = "".join(reconstructed_chunks)

        return final_text, applied_deltas, updated_sections


def apply_deterministic_repair(
    response_text: str,
    sections: list[Section],
    deltas: list[RepairDelta],
    locked_sections: set[str] | None = None,
    preserve_citations: bool = True,
) -> tuple[str, list[RepairDelta], list[Section]]:
    """Public helper executing deterministic section-level splicing."""
    splicer = DeterministicSectionSplicer(preserve_citations=preserve_citations)
    return splicer.splice(
        original_text=response_text,
        sections=sections,
        deltas=deltas,
        locked_sections=locked_sections,
    )


# ---------------------------------------------------------------------------
# Repair Engine
# ---------------------------------------------------------------------------

class RepairEngine:
    def __init__(self, provider: BaseProvider, config: PipelineConfig) -> None:
        self._provider = provider
        self._config = config
        self._strategy_map = {
            "clarity": "simplify wording and structure",
            "factuality": "verify claims and correct inaccuracies",
            "accuracy": "verify claims and correct inaccuracies",
            "depth": "expand technical reasoning and details",
            "completeness": "fill missing gaps and cover required points",
            "coherence": "improve transitions and logical flow",
        }

    async def repair(
        self,
        *,
        query: str,
        response_text: str,
        evaluation: EvaluationResult,
        criteria: list[Criterion],
        sections: list[Section],
        locked_sections: set[str] | None = None,
        strategy_overrides: dict[str, str] | None = None,
        max_edit_distance_ratio: float | None = None,
        localized_retry: bool = True,
    ) -> tuple[str, list[RepairDelta], list[str], list[str], int, float, bool]:
        failed = evaluation.failed
        prompt = self._build_prompt(
            query,
            response_text,
            failed,
            criteria,
            sections,
            evaluation,
            locked_sections,
            strategy_overrides,
            max_edit_distance_ratio=max_edit_distance_ratio,
            localized_only=False,
        )
        messages = [
            {"role": "system", "content": "You repair only failed criteria."},
            {"role": "user", "content": prompt},
        ]

        try:
            response = await self._provider.generate(
                model=self._config.repair_model or self._config.model,
                messages=messages,
            )
            content = response["choices"][0]["message"]["content"]
            usage = response.get("usage") or {}
            repair_tokens = int(usage.get("total_tokens", 0))
            payload = extract_json(content)
            deltas = _normalize_deltas(payload)
            repaired, applied_deltas, _ = apply_deterministic_repair(
                response_text=response_text,
                sections=sections,
                deltas=deltas,
                locked_sections=locked_sections,
                preserve_citations=True,
            )
            deltas = applied_deltas
            edit_ratio = _edit_distance_ratio(response_text, repaired)
            trust_region_violation = (
                max_edit_distance_ratio is not None
                and edit_ratio > max_edit_distance_ratio
            )
            if trust_region_violation and localized_retry:
                localized_prompt = self._build_prompt(
                    query,
                    response_text,
                    failed,
                    criteria,
                    sections,
                    evaluation,
                    locked_sections,
                    strategy_overrides,
                    max_edit_distance_ratio=max_edit_distance_ratio,
                    localized_only=True,
                )
                localized_messages = [
                    {"role": "system", "content": "You repair only failed criteria."},
                    {"role": "user", "content": localized_prompt},
                ]
                response = await self._provider.generate(
                    model=self._config.repair_model or self._config.model,
                    messages=localized_messages,
                )
                content = response["choices"][0]["message"]["content"]
                usage = response.get("usage") or {}
                repair_tokens = int(usage.get("total_tokens", 0))
                payload = extract_json(content)
                deltas = _normalize_deltas(payload)
                repaired, applied_deltas, _ = apply_deterministic_repair(
                    response_text=response_text,
                    sections=sections,
                    deltas=deltas,
                    locked_sections=locked_sections,
                    preserve_citations=True,
                )
                deltas = applied_deltas
                edit_ratio = _edit_distance_ratio(response_text, repaired)
                trust_region_violation = (
                    max_edit_distance_ratio is not None
                    and edit_ratio > max_edit_distance_ratio
                )

            strategies = [delta.strategy for delta in deltas]
            failed_sections = sorted({delta.section_id for delta in deltas})
            return (
                repaired,
                deltas,
                strategies,
                failed_sections,
                repair_tokens,
                edit_ratio,
                trust_region_violation,
            )
        except Exception as exc:
            raise RepairError("Repair failed") from exc

    def _build_prompt(
        self,
        query: str,
        response_text: str,
        failed: list[str],
        criteria: list[Criterion],
        sections: list[Section],
        evaluation: EvaluationResult,
        locked_sections: set[str] | None = None,
        strategy_overrides: dict[str, str] | None = None,
        max_edit_distance_ratio: float | None = None,
        localized_only: bool = False,
    ) -> str:
        instructions = []
        for result in evaluation.results:
            if not result.passed:
                if locked_sections and result.affected_section in locked_sections:
                    continue
                strategy = None
                if strategy_overrides:
                    strategy = strategy_overrides.get(result.name)
                if not strategy:
                    strategy = result.suggested_strategy or self._strategy_for(result.name)
                instructions.append(
                    {
                        "criterion": result.name,
                        "strategy": strategy,
                        "affected_section": result.affected_section,
                    }
                )

        locked_list = list(locked_sections) if locked_sections else []
        payload = {
            "query": query,
            "response": response_text,
            "failed_criteria": failed,
            "criteria": [criterion.model_dump() for criterion in criteria],
            "sections": [section.model_dump() for section in sections],
            "repair_instructions": instructions,
            "output_format": (
                "JSON array of {section_id, revised_text, criterion, strategy}"
            ),
            "instruction": "Repair ONLY failed criteria using minimal edits. Preserve all other content.",
        }
        if max_edit_distance_ratio is not None:
            payload["max_edit_distance_ratio"] = max_edit_distance_ratio
        if locked_list:
            payload["locked_sections"] = locked_list
        localized_note = " Keep edits localized and avoid broad rewrites." if localized_only else ""
        return (
            "Return ONLY deltas for the affected sections. "
            "Do not rewrite unaffected sections. "
            "Do NOT modify any sections listed in locked_sections. "
            "Keep edits minimal while improving failed criteria."
            f"{localized_note} "
            "Edits must respect max_edit_distance_ratio when provided. "
            "Return ONLY JSON.\n\n"
            f"{json.dumps(payload, ensure_ascii=True)}"
        )

    def _strategy_for(self, name: str) -> str:
        return self._strategy_map.get(name.lower(), "improve the criterion")


def _apply_deltas(
    sections: list[Section],
    deltas: list[RepairDelta],
    locked_sections: set[str] | None = None,
    original_text: str | None = None,
    preserve_citations: bool = True,
) -> str:
    """
    Backwards-compatible wrapper delegating to deterministic section splicing.
    """
    splicer = DeterministicSectionSplicer(preserve_citations=preserve_citations)
    text = original_text if original_text is not None else "\n\n".join(s.text for s in sections)
    repaired, _, _ = splicer.splice(
        original_text=text,
        sections=sections,
        deltas=deltas,
        locked_sections=locked_sections,
    )
    return repaired


def _normalize_deltas(payload: object) -> list[RepairDelta]:
    adapter = TypeAdapter(list[RepairDelta])
    if isinstance(payload, list):
        return adapter.validate_python(payload)
    if isinstance(payload, dict):
        transformed = [
            {
                "section_id": key,
                "revised_text": value,
                "criterion": "unknown",
                "strategy": "improve the criterion",
            }
            for key, value in payload.items()
        ]
        return adapter.validate_python(transformed)
    return adapter.validate_python(payload)


def _edit_distance_ratio(before: str, after: str) -> float:
    if not before and not after:
        return 0.0
    if not before:
        return 1.0
    matcher = difflib.SequenceMatcher(None, before, after)
    similarity = matcher.ratio()
    return max(0.0, min(1.0, 1.0 - similarity))
