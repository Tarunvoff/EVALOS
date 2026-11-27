from __future__ import annotations

import json
import pytest

from evalos.pipeline import Pipeline
from evalos.providers.base import BaseProvider
from evalos.rag.retriever import RetrievedDocument
from evalos.types import Criterion


class FullWorkflowProvider(BaseProvider):
    name = "full_workflow_provider"

    def __init__(self) -> None:
        self.repair_attempted = False

    async def generate(self, *, model: str, messages: list[dict], **kwargs) -> dict:
        system = messages[0]["content"]
        user = messages[1]["content"]

        if "generate evaluation criteria" in system:
            return {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                [
                                    {
                                        "name": "clarity",
                                        "description": "Clear presentation",
                                        "weight": 1.0,
                                        "threshold": 0.7,
                                    }
                                ]
                            )
                        }
                    }
                ]
            }

        if "adversarial evaluator" in system:
            # If repair was applied, return high passing score
            score = 0.92 if "REPAIRED_POLISHED" in user else 0.50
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
                                            "rationale": "High quality" if score >= 0.7 else "Needs repair",
                                            "confidence": 0.9,
                                            "affected_section": "s1" if score < 0.7 else None,
                                        }
                                    ]
                                }
                            )
                        }
                    }
                ]
            }

        if "unsupported or uncited spans" in system:
            return {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps([])
                        }
                    }
                ]
            }

        if "repair only failed criteria" in system:
            self.repair_attempted = True
            return {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                [
                                    {
                                        "section_id": "s1",
                                        "revised_text": "REPAIRED_POLISHED: The system operates at full efficiency [doc:src-1].",
                                        "criterion": "clarity",
                                        "strategy": "simplify wording and structure",
                                    }
                                ]
                            )
                        }
                    }
                ]
            }

        # Initial draft generation
        return {
            "choices": [
                {
                    "message": {
                        "content": "DRAFT_RAW: The system operates clunkily [doc:src-1]."
                    }
                }
            ]
        }

    async def stream(self, *, model: str, messages: list[dict]):
        yield None


@pytest.mark.asyncio
async def test_complete_reliability_engine_workflow():
    """
    Verifies the complete end-to-end reliability engine pipeline:
    1. Input query & retrieved documents enter EVALOS.
    2. Generation runs.
    3. Grounding & Citation verification execute.
    4. Adversarial evaluation detects failure.
    5. Selective repair produces deterministic deltas.
    6. Re-evaluation occurs.
    7. Invariant checker verifies hard invariants (citations, grounding, schema).
    8. Repair is safely accepted.
    9. Complete trace and metrics are returned.
    """
    provider = FullWorkflowProvider()
    pipeline = Pipeline(
        model="test-reliability-model",
        provider_instance=provider,
    )

    docs = [
        {"id": "src-1", "text": "The system operates at full efficiency across all clusters."}
    ]
    citations = [
        {"claim": "The system operates at full efficiency.", "document_id": "src-1"}
    ]

    response = await pipeline.generate(
        query="Explain system operational status",
        optimize_for=["clarity"],
        retrieved_documents=docs,
        citations=citations,
    )

    # 1. Assert repair was executed and accepted
    assert provider.repair_attempted is True
    assert "REPAIRED_POLISHED" in response.text
    assert "[doc:src-1]" in response.text

    # 2. Assert evaluation and metrics
    assert response.evaluation is not None
    assert response.evaluation.passed is True
    assert response.evaluation.weighted_score >= 0.70
    assert response.metrics.repairs == 1
    assert response.metrics.rollback_count == 0

    # 3. Assert complete trace verification
    trace = response.trace
    assert trace is not None
    step_names = [s.name for s in trace.steps]
    assert "criteria_generated" in step_names
    assert "generation" in step_names
    assert "repair_attempt" in step_names
    assert "repair_evaluation" in step_names
    assert "repair_applied" in step_names
