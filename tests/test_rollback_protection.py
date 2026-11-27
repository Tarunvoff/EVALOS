from __future__ import annotations

import json
import pytest

from evalos.invariants import ReliabilityInvariantChecker, RollbackDecision
from evalos.pipeline import Pipeline
from evalos.providers.base import BaseProvider
from evalos.rag.retriever import RetrievedDocument
from evalos.types import Criterion, CriterionResult, EvaluationResult, Section


# ---------------------------------------------------------------------------
# Test Helpers
# ---------------------------------------------------------------------------

def _make_eval(score: float, passed: bool, failed: list[str] | None = None) -> EvaluationResult:
    failed = failed or []
    return EvaluationResult(
        score=score,
        weighted_score=score,
        passed=passed,
        failed=failed,
        results=[
            CriterionResult(
                name=f,
                score=0.4,
                passed=False,
                rationale="low",
                confidence=0.9,
            )
            for f in failed
        ]
        + (
            [CriterionResult(name="clarity", score=score, passed=passed, rationale="ok", confidence=0.9)]
            if "clarity" not in failed
            else []
        ),
    )


def _make_sections(text: str) -> list[Section]:
    parts = text.split("\n\n")
    sections = []
    cursor = 0
    for idx, part in enumerate(parts, start=1):
        start = cursor
        end = cursor + len(part)
        sections.append(Section(id=f"s{idx}", text=part, start=start, end=end))
        cursor = end + 2
    return sections


# ---------------------------------------------------------------------------
# 1. Repair accepted when all required checks pass
# ---------------------------------------------------------------------------

def test_repair_accepted_when_all_checks_pass():
    checker = ReliabilityInvariantChecker()
    orig = "Intro section.\n\nRaw body.\n\nOutro section."
    repaired = "Intro section.\n\nPolished body.\n\nOutro section."
    sections = _make_sections(orig)
    criteria = [Criterion(name="clarity", description="Clear")]

    cur_eval = _make_eval(0.5, False, ["clarity"])
    new_eval = _make_eval(0.85, True, [])

    decision = checker.evaluate_repair(
        original_text=orig,
        repaired_text=repaired,
        current_eval=cur_eval,
        new_eval=new_eval,
        criteria=criteria,
        sections=sections,
    )

    assert decision.action == "accept"
    assert decision.reason == "all_invariants_satisfied"
    assert len(decision.violated_invariants) == 0


# ---------------------------------------------------------------------------
# 2. Repair rejected due to unsupported critical claim (Contradiction)
# ---------------------------------------------------------------------------

def test_repair_rejected_due_to_unsupported_grounding_claim():
    checker = ReliabilityInvariantChecker()
    orig = "The network operates normally."
    # Repair introduces a direct contradiction against retrieved source
    repaired = "The system prohibits TLS encryption."
    docs = [RetrievedDocument(id="doc1", text="The system supports TLS encryption across all endpoints.")]
    sections = _make_sections(orig)
    criteria = [Criterion(name="clarity", description="Clear")]

    cur_eval = _make_eval(0.5, False, ["clarity"])
    new_eval = _make_eval(0.9, True, [])  # High quality score!

    decision = checker.evaluate_repair(
        original_text=orig,
        repaired_text=repaired,
        current_eval=cur_eval,
        new_eval=new_eval,
        criteria=criteria,
        sections=sections,
        retrieved_documents=docs,
    )

    assert decision.action == "rollback"
    assert "grounding_violation" in decision.reason
    assert any("contradiction" in v for v in decision.violated_invariants)


# ---------------------------------------------------------------------------
# 3. Repair rejected due to invalid citation
# ---------------------------------------------------------------------------

def test_repair_rejected_due_to_invalid_citation():
    checker = ReliabilityInvariantChecker()
    orig = "The database cluster passed audit [doc:valid1]."
    # Repair invents a hallucinated citation to non-existent doc
    repaired = "The database cluster passed audit [doc:ghost99]."
    docs = [RetrievedDocument(id="valid1", text="Cluster audit passed.")]
    sections = _make_sections(orig)
    criteria = [Criterion(name="clarity", description="Clear")]

    cur_eval = _make_eval(0.5, False)
    new_eval = _make_eval(0.9, True)

    decision = checker.evaluate_repair(
        original_text=orig,
        repaired_text=repaired,
        current_eval=cur_eval,
        new_eval=new_eval,
        criteria=criteria,
        sections=sections,
        retrieved_documents=docs,
    )

    assert decision.action == "rollback"
    assert any("citation" in v for v in decision.violated_invariants)


# ---------------------------------------------------------------------------
# 4. Repair rejected due to broken schema (corrupted JSON)
# ---------------------------------------------------------------------------

def test_repair_rejected_due_to_broken_schema():
    checker = ReliabilityInvariantChecker()
    orig = json.dumps({"status": "healthy", "uptime_pct": 99.9})
    # Repair breaks JSON syntax
    repaired = '{"status": "healthy", "uptime_pct": 99.9, broken_json...'
    sections = _make_sections(orig)
    criteria = [Criterion(name="format", description="Valid JSON")]

    cur_eval = _make_eval(0.6, False)
    new_eval = _make_eval(0.95, True)

    decision = checker.evaluate_repair(
        original_text=orig,
        repaired_text=repaired,
        current_eval=cur_eval,
        new_eval=new_eval,
        criteria=criteria,
        sections=sections,
    )

    assert decision.action == "rollback"
    assert any("broken_json_schema" in v for v in decision.violated_invariants)


# ---------------------------------------------------------------------------
# 5. Repair rejected due to corrupted unaffected/locked section
# ---------------------------------------------------------------------------

def test_repair_rejected_due_to_corrupted_locked_section():
    checker = ReliabilityInvariantChecker()
    orig = "Header.\n\nSection 2 (STABLE AND LOCKED).\n\nDraft Section 3."
    # Repair mutates locked section 2
    repaired = "Header.\n\nSection 2 (TAMPERED).\n\nPolished Section 3."
    sections = _make_sections(orig)
    criteria = [Criterion(name="clarity", description="Clear")]

    cur_eval = _make_eval(0.5, False)
    new_eval = _make_eval(0.88, True)

    decision = checker.evaluate_repair(
        original_text=orig,
        repaired_text=repaired,
        current_eval=cur_eval,
        new_eval=new_eval,
        criteria=criteria,
        sections=sections,
        locked_sections={"s2"},
    )

    assert decision.action == "rollback"
    assert any("locked_section_s2_modified" in v for v in decision.violated_invariants)


# ---------------------------------------------------------------------------
# 6. Repair rejected despite a higher aggregate score
# ---------------------------------------------------------------------------

def test_repair_rejected_despite_higher_aggregate_score():
    checker = ReliabilityInvariantChecker()
    orig = "Fact [doc:src1]."
    # Score jumps from 0.50 to 0.98, but citation is stripped
    repaired = "Rewritten statement with no citation."
    sections = _make_sections(orig)
    criteria = [Criterion(name="clarity", description="Clear")]

    cur_eval = _make_eval(0.50, False)
    new_eval = _make_eval(0.98, True)  # Massive improvement

    decision = checker.evaluate_repair(
        original_text=orig,
        repaired_text=repaired,
        current_eval=cur_eval,
        new_eval=new_eval,
        criteria=criteria,
        sections=sections,
    )

    # Invariant failure VETOES score improvement
    assert decision.action == "rollback"
    assert decision.score_after == 0.98
    assert any("citations_stripped" in v for v in decision.violated_invariants)


# ---------------------------------------------------------------------------
# 7. Rollback after score degradation
# ---------------------------------------------------------------------------

def test_rollback_after_score_degradation():
    checker = ReliabilityInvariantChecker()
    orig = "Good baseline."
    repaired = "Worse revision."
    sections = _make_sections(orig)
    criteria = [Criterion(name="clarity", description="Clear")]

    cur_eval = _make_eval(0.80, True)
    new_eval = _make_eval(0.65, False)  # Degraded score

    decision = checker.evaluate_repair(
        original_text=orig,
        repaired_text=repaired,
        current_eval=cur_eval,
        new_eval=new_eval,
        criteria=criteria,
        sections=sections,
    )

    assert decision.action == "rollback"
    assert decision.reason == "repair_degraded_score"


# ---------------------------------------------------------------------------
# 8. Original response preserved end-to-end in Pipeline
# ---------------------------------------------------------------------------

class FakeAdversarialRepairProvider(BaseProvider):
    name = "fake_adversarial"

    async def generate(self, *, model: str, messages: list[dict], **kwargs) -> dict:
        system = messages[0]["content"]
        user = messages[1]["content"]

        if "generate evaluation criteria" in system:
            return {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                [{"name": "clarity", "description": "desc", "weight": 1.0, "threshold": 0.7}]
                            )
                        }
                    }
                ]
            }

        if "adversarial evaluator" in system:
            # Score degrades after repair!
            score = 0.6 if "DEGRADED" in user else 0.5
            # Make sure it passes low score to trigger rollback
            if "DEGRADED" in user:
                score = 0.3
            return {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "results": [
                                        {
                                            "name": "clarity",
                                            "score": score,
                                            "passed": score >= 0.7,
                                            "rationale": "eval",
                                            "confidence": 0.9,
                                            "affected_section": "s1",
                                        }
                                    ]
                                }
                            )
                        }
                    }
                ]
            }

        if "repair only failed criteria" in system:
            # Propose a degraded repair
            return {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                [
                                    {
                                        "section_id": "s1",
                                        "revised_text": "DEGRADED",
                                        "criterion": "clarity",
                                        "strategy": "rewrite",
                                    }
                                ]
                            )
                        }
                    }
                ]
            }

        return {"choices": [{"message": {"content": "ORIGINAL_SAFE_TEXT"}}]}

    async def stream(self, *, model: str, messages: list[dict]):
        yield None


@pytest.mark.asyncio
async def test_pipeline_preserves_original_response_on_rollback():
    pipeline = Pipeline(
        model="test-model",
        provider_instance=FakeAdversarialRepairProvider(),
    )
    response = await pipeline.generate(query="test", optimize_for=["clarity"])

    # Pipeline successfully reverted to the original safe text!
    assert response.text == "ORIGINAL_SAFE_TEXT"
    assert response.metrics.rollback_count > 0


# ---------------------------------------------------------------------------
# 9. No repair needed when evaluation already passes
# ---------------------------------------------------------------------------

class FakePassingProvider(BaseProvider):
    name = "fake_passing"

    async def generate(self, *, model: str, messages: list[dict], **kwargs) -> dict:
        system = messages[0]["content"]
        if "generate evaluation criteria" in system:
            return {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                [{"name": "clarity", "description": "desc", "weight": 1.0, "threshold": 0.7}]
                            )
                        }
                    }
                ]
            }
        if "adversarial evaluator" in system:
            return {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "results": [
                                        {
                                            "name": "clarity",
                                            "score": 0.95,
                                            "passed": True,
                                            "rationale": "perfect",
                                            "confidence": 0.95,
                                        }
                                    ]
                                }
                            )
                        }
                    }
                ]
            }
        return {"choices": [{"message": {"content": "PERFECT_OUTPUT"}}]}

    async def stream(self, *, model: str, messages: list[dict]):
        yield None


@pytest.mark.asyncio
async def test_no_repair_needed_when_initial_evaluation_passes():
    pipeline = Pipeline(
        model="test-model",
        provider_instance=FakePassingProvider(),
    )
    response = await pipeline.generate(query="test", optimize_for=["clarity"])

    assert response.text == "PERFECT_OUTPUT"
    assert response.metrics.repairs == 0
    assert response.metrics.rollback_count == 0


# ---------------------------------------------------------------------------
# 10. Repeated deterministic decisions
# ---------------------------------------------------------------------------

def test_repeated_deterministic_decisions():
    checker = ReliabilityInvariantChecker()
    orig = "Intro."
    repaired = "Polished intro."
    sections = _make_sections(orig)
    criteria = [Criterion(name="clarity", description="desc")]
    cur_eval = _make_eval(0.5, False)
    new_eval = _make_eval(0.85, True)

    decisions = []
    for _ in range(100):
        d = checker.evaluate_repair(
            original_text=orig,
            repaired_text=repaired,
            current_eval=cur_eval,
            new_eval=new_eval,
            criteria=criteria,
            sections=sections,
        )
        decisions.append(d.model_dump_json())

    # 100 identical decisions
    assert len(set(decisions)) == 1


# ---------------------------------------------------------------------------
# 11. Multiple invariant violations tracked simultaneously
# ---------------------------------------------------------------------------

def test_multiple_invariant_violations_tracked():
    checker = ReliabilityInvariantChecker()
    orig = json.dumps({"key": "val", "cite": "[doc:v1]"})
    # Repaired breaks JSON AND strips citation
    repaired = "Not a json and stripped citation"
    sections = _make_sections(orig)
    criteria = [Criterion(name="c", description="d")]
    cur_eval = _make_eval(0.5, False)
    new_eval = _make_eval(0.9, True)

    decision = checker.evaluate_repair(
        original_text=orig,
        repaired_text=repaired,
        current_eval=cur_eval,
        new_eval=new_eval,
        criteria=criteria,
        sections=sections,
    )

    assert decision.action == "rollback"
    assert len(decision.violated_invariants) >= 2
    assert any("broken_json_schema" in v for v in decision.violated_invariants)
    assert any("citations_stripped" in v for v in decision.violated_invariants)


# ---------------------------------------------------------------------------
# 12. Missing or unavailable evaluator results handled gracefully
# ---------------------------------------------------------------------------

def test_missing_evaluator_results_handled_gracefully():
    checker = ReliabilityInvariantChecker()
    orig = "Text"
    repaired = "Repaired"
    sections = _make_sections(orig)
    criteria = [Criterion(name="clarity", description="desc")]

    # Empty results
    cur_eval = EvaluationResult(score=0.5, weighted_score=0.5, passed=False, failed=[], results=[])
    new_eval = EvaluationResult(score=0.8, weighted_score=0.8, passed=True, failed=[], results=[])

    decision = checker.evaluate_repair(
        original_text=orig,
        repaired_text=repaired,
        current_eval=cur_eval,
        new_eval=new_eval,
        criteria=criteria,
        sections=sections,
    )

    assert decision.action == "accept"
