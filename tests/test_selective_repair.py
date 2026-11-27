from __future__ import annotations

import pytest

from evalos.config import PipelineConfig
from evalos.errors import RepairError
from evalos.providers.base import BaseProvider
from evalos.repair import (
    DeterministicSectionSplicer,
    RepairEngine,
    apply_deterministic_repair,
    extract_citations,
    preserve_section_citations,
)
from evalos.types import Criterion, CriterionResult, EvaluationResult, RepairDelta, Section


def _make_sections(text: str) -> list[Section]:
    """Helper to create section models aligned with text."""
    parts = text.split("\n\n")
    sections = []
    cursor = 0
    for idx, part in enumerate(parts, start=1):
        start = cursor
        end = cursor + len(part)
        sections.append(Section(id=f"s{idx}", text=part, start=start, end=end))
        cursor = end + 2  # account for \n\n
    return sections


# ---------------------------------------------------------------------------
# 1. Single-section repair
# ---------------------------------------------------------------------------

def test_single_section_repair():
    text = "Introduction section.\n\nFlawed middle section.\n\nConclusion section."
    sections = _make_sections(text)
    deltas = [
        RepairDelta(
            section_id="s2",
            revised_text="Repaired middle section.",
            criterion="clarity",
            strategy="simplify",
        )
    ]

    repaired, applied, updated = apply_deterministic_repair(text, sections, deltas)

    assert repaired == "Introduction section.\n\nRepaired middle section.\n\nConclusion section."
    assert len(applied) == 1
    assert applied[0].section_id == "s2"
    assert updated[0].text == "Introduction section."
    assert updated[1].text == "Repaired middle section."
    assert updated[2].text == "Conclusion section."


# ---------------------------------------------------------------------------
# 2. Multiple-section repair
# ---------------------------------------------------------------------------

def test_multiple_section_repair():
    text = "Section 1 raw.\n\nSection 2 intact.\n\nSection 3 raw."
    sections = _make_sections(text)
    deltas = [
        RepairDelta(section_id="s1", revised_text="Section 1 fixed.", criterion="c1", strategy="fix"),
        RepairDelta(section_id="s3", revised_text="Section 3 fixed.", criterion="c2", strategy="fix"),
    ]

    repaired, applied, updated = apply_deterministic_repair(text, sections, deltas)

    assert repaired == "Section 1 fixed.\n\nSection 2 intact.\n\nSection 3 fixed."
    assert len(applied) == 2
    assert updated[1].text == "Section 2 intact."


# ---------------------------------------------------------------------------
# 3. Repair that increases text length
# ---------------------------------------------------------------------------

def test_repair_increases_text_length():
    text = "Start.\n\nShort.\n\nEnd."
    sections = _make_sections(text)
    long_revision = "This is a substantially longer revised middle paragraph with thorough details."
    deltas = [
        RepairDelta(section_id="s2", revised_text=long_revision, criterion="depth", strategy="expand")
    ]

    repaired, _, updated = apply_deterministic_repair(text, sections, deltas)

    assert repaired == f"Start.\n\n{long_revision}\n\nEnd."
    # Verify downstream section offset was correctly shifted forward
    assert updated[2].text == "End."
    assert updated[2].start == len("Start.\n\n") + len(long_revision) + 2
    assert repaired[updated[2].start:updated[2].end] == "End."


# ---------------------------------------------------------------------------
# 4. Repair that decreases text length
# ---------------------------------------------------------------------------

def test_repair_decreases_text_length():
    text = "Start.\n\nA very long verbose paragraph that goes on and on needlessly.\n\nEnd."
    sections = _make_sections(text)
    short_revision = "Concise text."
    deltas = [
        RepairDelta(section_id="s2", revised_text=short_revision, criterion="clarity", strategy="simplify")
    ]

    repaired, _, updated = apply_deterministic_repair(text, sections, deltas)

    assert repaired == f"Start.\n\n{short_revision}\n\nEnd."
    # Verify downstream section offset was correctly shifted backward
    assert updated[2].text == "End."
    assert updated[2].start == len("Start.\n\n") + len(short_revision) + 2
    assert repaired[updated[2].start:updated[2].end] == "End."


# ---------------------------------------------------------------------------
# 5. Repair at the beginning
# ---------------------------------------------------------------------------

def test_repair_at_beginning():
    text = "Initial preamble.\n\nBody paragraph.\n\nFooter."
    sections = _make_sections(text)
    deltas = [
        RepairDelta(section_id="s1", revised_text="Upgraded preamble.", criterion="intro", strategy="polish")
    ]

    repaired, _, updated = apply_deterministic_repair(text, sections, deltas)

    assert repaired.startswith("Upgraded preamble.")
    assert updated[0].start == 0
    assert updated[0].end == len("Upgraded preamble.")
    assert updated[1].text == "Body paragraph."


# ---------------------------------------------------------------------------
# 6. Repair at the end
# ---------------------------------------------------------------------------

def test_repair_at_end():
    text = "Header.\n\nBody.\n\nDraft conclusion."
    sections = _make_sections(text)
    deltas = [
        RepairDelta(section_id="s3", revised_text="Final polished conclusion.", criterion="end", strategy="polish")
    ]

    repaired, _, updated = apply_deterministic_repair(text, sections, deltas)

    assert repaired.endswith("Final polished conclusion.")
    assert updated[2].text == "Final polished conclusion."
    assert repaired[updated[2].start:updated[2].end] == "Final polished conclusion."


# ---------------------------------------------------------------------------
# 7. Adjacent section repairs
# ---------------------------------------------------------------------------

def test_adjacent_section_repairs():
    text = "Part 1.\n\nPart 2.\n\nPart 3."
    sections = _make_sections(text)
    deltas = [
        RepairDelta(section_id="s1", revised_text="Part 1 upgraded.", criterion="c1", strategy="s1"),
        RepairDelta(section_id="s2", revised_text="Part 2 upgraded.", criterion="c2", strategy="s2"),
    ]

    repaired, applied, updated = apply_deterministic_repair(text, sections, deltas)

    assert repaired == "Part 1 upgraded.\n\nPart 2 upgraded.\n\nPart 3."
    assert len(applied) == 2
    assert updated[0].text == "Part 1 upgraded."
    assert updated[1].text == "Part 2 upgraded."
    assert updated[2].text == "Part 3."


# ---------------------------------------------------------------------------
# 8. Overlapping repair requests (Conflict Resolution)
# ---------------------------------------------------------------------------

def test_overlapping_repair_requests_deduplicated():
    text = "Alpha.\n\nBeta.\n\nGamma."
    sections = _make_sections(text)
    deltas = [
        RepairDelta(section_id="s2", revised_text="Beta first fix.", criterion="c1", strategy="s1"),
        RepairDelta(section_id="s2", revised_text="Beta second conflicting fix.", criterion="c2", strategy="s2"),
    ]

    repaired, applied, updated = apply_deterministic_repair(text, sections, deltas)

    # First valid delta applied deterministically, conflicting duplicate safely ignored
    assert len(applied) == 1
    assert applied[0].revised_text == "Beta first fix."
    assert updated[1].text == "Beta first fix."


# ---------------------------------------------------------------------------
# 9. Empty replacement (Deletion / Blank)
# ---------------------------------------------------------------------------

def test_empty_replacement_preserves_boundaries():
    text = "Section 1.\n\nRemove me.\n\nSection 3."
    sections = _make_sections(text)
    deltas = [
        RepairDelta(section_id="s2", revised_text="", criterion="remove", strategy="delete")
    ]

    repaired, applied, updated = apply_deterministic_repair(text, sections, deltas)

    assert len(applied) == 1
    assert updated[1].text == ""
    assert updated[2].text == "Section 3."
    assert repaired[updated[2].start:updated[2].end] == "Section 3."


# ---------------------------------------------------------------------------
# 10. Invalid boundaries & unknown section IDs safely ignored
# ---------------------------------------------------------------------------

def test_invalid_boundaries_ignored():
    text = "Valid paragraph 1.\n\nValid paragraph 2."
    sections = _make_sections(text)
    deltas = [
        RepairDelta(section_id="s_nonexistent_99", revised_text="Ghost fix.", criterion="c", strategy="s")
    ]

    repaired, applied, updated = apply_deterministic_repair(text, sections, deltas)

    # Original text is completely preserved
    assert repaired == text
    assert len(applied) == 0
    assert len(updated) == 2


# ---------------------------------------------------------------------------
# 11. Preservation of unaffected content byte-for-byte
# ---------------------------------------------------------------------------

def test_preservation_of_unaffected_content():
    text = "Exact formatting   with spaces.\n\nMiddle error.\n\nSpecial characters: $100 & % @ #."
    sections = _make_sections(text)
    deltas = [
        RepairDelta(section_id="s2", revised_text="Middle fixed.", criterion="c", strategy="s")
    ]

    repaired, _, updated = apply_deterministic_repair(text, sections, deltas)

    assert repaired == "Exact formatting   with spaces.\n\nMiddle fixed.\n\nSpecial characters: $100 & % @ #."
    assert updated[0].text == "Exact formatting   with spaces."
    assert updated[2].text == "Special characters: $100 & % @ #."


# ---------------------------------------------------------------------------
# 12. Failed repair recovery (No corruption on provider failure)
# ---------------------------------------------------------------------------

class FailingProvider(BaseProvider):
    name = "failing"

    async def generate(self, *, model: str, messages: list[dict], **kwargs) -> dict:
        raise RuntimeError("LLM service unavailable")

    async def stream(self, *, model: str, messages: list[dict]):
        yield None


@pytest.mark.asyncio
async def test_failed_repair_raises_repair_error_without_corrupting_state():
    config = PipelineConfig(model="test")
    engine = RepairEngine(provider=FailingProvider(), config=config)
    eval_res = EvaluationResult(
        score=0.4,
        weighted_score=0.4,
        passed=False,
        failed=["clarity"],
        results=[
            CriterionResult(
                name="clarity",
                score=0.4,
                passed=False,
                rationale="low",
                confidence=0.9,
                affected_section="s1",
            )
        ],
    )
    sections = [Section(id="s1", text="Original text", start=0, end=13)]

    with pytest.raises(RepairError):
        await engine.repair(
            query="test",
            response_text="Original text",
            evaluation=eval_res,
            criteria=[Criterion(name="clarity", description="desc")],
            sections=sections,
        )


# ---------------------------------------------------------------------------
# 13. Citation preservation
# ---------------------------------------------------------------------------

def test_citation_preservation_when_omitted_in_revision():
    orig_text = "The system achieved 99.9% uptime [doc:src-1] and passed audit [2]."
    rev_text = "The system achieved flawless 99.9% operational availability."
    
    preserved = preserve_section_citations(orig_text, rev_text)
    
    assert "[doc:src-1]" in preserved
    assert "[2]" in preserved
    assert preserved == "The system achieved flawless 99.9% operational availability [doc:src-1] [2]."


def test_citation_preservation_via_splicer():
    text = "First intro.\n\nFact supported here [doc:1] and there [3].\n\nOutro."
    sections = _make_sections(text)
    # The revision attempts to rewrite without citations
    deltas = [
        RepairDelta(
            section_id="s2",
            revised_text="Rewritten fact with improved clarity.",
            criterion="clarity",
            strategy="rewrite",
        )
    ]

    repaired, applied, updated = apply_deterministic_repair(text, sections, deltas, preserve_citations=True)

    assert "[doc:1]" in repaired
    assert "[3]" in repaired
    assert "[doc:1]" in updated[1].text
    assert "[3]" in updated[1].text


# ---------------------------------------------------------------------------
# 14. Repeated deterministic execution
# ---------------------------------------------------------------------------

def test_repeated_deterministic_execution():
    text = "Section 1.\n\nSection 2 with [doc:A].\n\nSection 3."
    sections = _make_sections(text)
    deltas = [
        RepairDelta(section_id="s2", revised_text="Section 2 improved.", criterion="c", strategy="s")
    ]

    results = []
    for _ in range(100):
        repaired, _, _ = apply_deterministic_repair(text, sections, deltas)
        results.append(repaired)

    # Every single iteration produces the exact same string
    assert len(set(results)) == 1


# ---------------------------------------------------------------------------
# 15. Locked section enforcement
# ---------------------------------------------------------------------------

def test_locked_sections_are_strictly_preserved():
    text = "Section 1.\n\nSection 2 (LOCKED).\n\nSection 3."
    sections = _make_sections(text)
    deltas = [
        RepairDelta(section_id="s1", revised_text="Section 1 revised.", criterion="c1", strategy="s"),
        RepairDelta(section_id="s2", revised_text="Section 2 UNAUTHORIZED.", criterion="c2", strategy="s"),
        RepairDelta(section_id="s3", revised_text="Section 3 revised.", criterion="c3", strategy="s"),
    ]

    repaired, applied, updated = apply_deterministic_repair(
        text, sections, deltas, locked_sections={"s2"}
    )

    assert "Section 1 revised." in repaired
    assert "Section 2 (LOCKED)." in repaired
    assert "Section 2 UNAUTHORIZED." not in repaired
    assert "Section 3 revised." in repaired
    assert len(applied) == 2
    assert updated[1].text == "Section 2 (LOCKED)."
