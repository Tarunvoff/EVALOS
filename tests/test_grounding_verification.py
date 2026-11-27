from __future__ import annotations

import time
import pytest

from evalos.rag.grounding import (
    ClaimSupport,
    DeterministicGroundingVerifier,
    GroundingEvaluator,
    GroundingResult,
    verify_claim_support,
)
from evalos.rag.retriever import CitationMapping, CitationSpan, RetrievedDocument
from evalos.rag.citation import CitationEvaluator


# 1. Exact factual match
def test_fixture_exact_match():
    doc = RetrievedDocument(
        id="doc_1",
        text="The Hubble Space Telescope was launched into low Earth orbit in 1990.",
    )
    claim = "The Hubble Space Telescope was launched into low Earth orbit in 1990."
    evaluator = GroundingEvaluator()
    res = evaluator.evaluate(
        retrieved_documents=[doc],
        generated_response=claim,
        claim_map={"c1": claim},
    )
    assert len(res.supported_claims) == 1
    assert res.supported_claims[0].support_score == 1.0
    assert res.supported_claims[0].support_type == "supported"
    assert res.grounding_score == 1.0


# 2. Clear paraphrase
def test_fixture_clear_paraphrase():
    doc = RetrievedDocument(
        id="doc_auto",
        text="The vehicle was produced by General Motors in Detroit.",
    )
    claim = "General Motors manufactured the automobile in Detroit."
    evaluator = GroundingEvaluator()
    res = evaluator.evaluate(
        retrieved_documents=[doc],
        generated_response=claim,
        claim_map={"c1": claim},
    )
    assert len(res.supported_claims) == 1
    assert res.supported_claims[0].support_score >= 0.75
    assert res.supported_claims[0].support_type == "supported"


# 3. Direct contradiction (antonyms)
def test_fixture_direct_contradiction():
    doc = RetrievedDocument(
        id="doc_sec",
        text="The server supports TLS 1.3 encryption protocols.",
    )
    claim = "The server prohibits TLS 1.3 encryption protocols."
    evaluator = GroundingEvaluator()
    res = evaluator.evaluate(
        retrieved_documents=[doc],
        generated_response=claim,
        claim_map={"c1": claim},
    )
    assert len(res.unsupported_claims) == 1
    assert res.unsupported_claims[0].support_score == 0.0
    assert res.unsupported_claims[0].reason == "contradiction"
    assert res.grounding_score == 0.0


# 4. Negation mismatch
def test_fixture_negation():
    doc = RetrievedDocument(
        id="doc_auth",
        text="The system supports two-factor authentication for all logins.",
    )
    claim = "The system does not support two-factor authentication for all logins."
    evaluator = GroundingEvaluator()
    res = evaluator.evaluate(
        retrieved_documents=[doc],
        generated_response=claim,
        claim_map={"c1": claim},
    )
    assert len(res.unsupported_claims) == 1
    assert res.unsupported_claims[0].support_score == 0.0
    assert res.unsupported_claims[0].reason == "contradiction"
    assert res.grounding_score == 0.0


# 5. Numeric mismatch
def test_fixture_numeric_mismatch():
    doc = RetrievedDocument(
        id="doc_fin",
        text="Quarterly profits rose to 45 million this year.",
    )
    claim = "Quarterly profits rose to 95 million this year."
    evaluator = GroundingEvaluator()
    res = evaluator.evaluate(
        retrieved_documents=[doc],
        generated_response=claim,
        claim_map={"c1": claim},
    )
    assert len(res.unsupported_claims) == 1
    assert res.unsupported_claims[0].support_score == 0.0
    assert res.unsupported_claims[0].reason == "numeric_mismatch"
    assert res.grounding_score == 0.0


# 6. Date mismatch
def test_fixture_date_mismatch():
    doc = RetrievedDocument(
        id="doc_hist",
        text="The historic treaty was signed in Paris in 1945.",
    )
    claim = "The historic treaty was signed in Paris in 1999."
    evaluator = GroundingEvaluator()
    res = evaluator.evaluate(
        retrieved_documents=[doc],
        generated_response=claim,
        claim_map={"c1": claim},
    )
    assert len(res.unsupported_claims) == 1
    assert res.unsupported_claims[0].support_score == 0.0
    assert res.unsupported_claims[0].reason == "numeric_mismatch"
    assert res.grounding_score == 0.0


# 7. Entity mismatch
def test_fixture_entity_mismatch():
    doc = RetrievedDocument(
        id="doc_sci",
        text="Dr. Jonas Salk developed the first inactivated polio vaccine.",
    )
    claim = "Dr. Albert Sabin developed the first inactivated polio vaccine."
    evaluator = GroundingEvaluator()
    res = evaluator.evaluate(
        retrieved_documents=[doc],
        generated_response=claim,
        claim_map={"c1": claim},
    )
    # The claim contains different entity names; score is low or rejected
    assert len(res.unsupported_claims) == 1
    assert res.unsupported_claims[0].support_type == "unsupported"


# 8. Partially supported claim
def test_fixture_partially_supported():
    doc = RetrievedDocument(
        id="doc_proj",
        text="The research project was funded by NSF and completed on schedule.",
    )
    claim = "The research project was funded by NSF and received an international award."
    evaluator = GroundingEvaluator()
    res = evaluator.evaluate(
        retrieved_documents=[doc],
        generated_response=claim,
        claim_map={"c1": claim},
    )
    assert len(res.partial_claims) == 1
    assert 0.45 <= res.partial_claims[0].support_score < 0.75
    assert res.partial_claims[0].support_type == "partial"
    assert res.grounding_score == 0.5


# 9. Unsupported claim
def test_fixture_unsupported():
    doc = RetrievedDocument(
        id="doc_nature",
        text="Marine biologists studied coral reef biodiversity in the Caribbean.",
    )
    claim = "The spacecraft entered Martian orbit successfully."
    evaluator = GroundingEvaluator()
    res = evaluator.evaluate(
        retrieved_documents=[doc],
        generated_response=claim,
        claim_map={"c1": claim},
    )
    assert len(res.unsupported_claims) == 1
    assert res.unsupported_claims[0].support_score < 0.45
    assert res.grounding_score == 0.0


# 10. Multiple-source evidence pooling
def test_fixture_multiple_source_evidence():
    doc_1 = RetrievedDocument(
        id="doc_part1",
        text="The international conference was organized and held in Berlin.",
    )
    doc_2 = RetrievedDocument(
        id="doc_part2",
        text="Keynote speakers focused on quantum computing hardware architectures.",
    )
    claim = "The conference held in Berlin covered quantum computing architectures."
    evaluator = GroundingEvaluator(enable_multi_source=True)
    res = evaluator.evaluate(
        retrieved_documents=[doc_1, doc_2],
        generated_response=claim,
        claim_map={"c1": claim},
    )
    assert len(res.supported_claims) == 1
    assert res.supported_claims[0].doc_id == "multi_source"
    assert res.supported_claims[0].reason == "multi_source_support"
    assert res.grounding_score == 1.0


# 11. Irrelevant retrieved document
def test_fixture_irrelevant_document():
    doc = RetrievedDocument(
        id="doc_recipe",
        text="Chocolate chip cookies require butter, sugar, flour, and baking soda.",
    )
    claim = "Quantum teleportation transfers quantum information between entangled pairs."
    evaluator = GroundingEvaluator()
    res = evaluator.evaluate(
        retrieved_documents=[doc],
        generated_response=claim,
        claim_map={"c1": claim},
    )
    assert len(res.unsupported_claims) == 1
    assert res.unsupported_claims[0].support_score == 0.0
    assert res.grounding_score == 0.0


# 12. Conflicting retrieved documents
def test_fixture_conflicting_documents():
    doc_a = RetrievedDocument(
        id="doc_a",
        text="The Golden Gate Bridge was completed in 1937.",
    )
    doc_b = RetrievedDocument(
        id="doc_b",
        text="The Golden Gate Bridge prohibits pedestrian traffic.",
    )
    # Claim: Bridge supports pedestrian traffic
    # doc_b directly contradicts, while doc_a mentions bridge completion
    claim = "The Golden Gate Bridge supports pedestrian traffic."
    evaluator = GroundingEvaluator()
    res = evaluator.evaluate(
        retrieved_documents=[doc_a, doc_b],
        generated_response=claim,
        claim_map={"c1": claim},
    )
    # Contradiction detected from doc_b
    assert len(res.unsupported_claims) == 1
    assert res.unsupported_claims[0].reason == "contradiction"


# 13. Citation evaluator integration with enhanced grounding
def test_citation_evaluator_rejects_contradictory_citation():
    doc = RetrievedDocument(
        id="doc_1",
        text="The system supports authentication protocols.",
    )
    claim_text = "The system prohibits authentication protocols."
    grounding_eval = GroundingEvaluator()
    citation_eval = CitationEvaluator()

    grounding = grounding_eval.evaluate(
        retrieved_documents=[doc],
        generated_response=claim_text,
        claim_map={"c1": claim_text},
    )
    citations = [
        CitationMapping(
            claim_id="c1",
            doc_id="doc_1",
            span=CitationSpan(start=0, end=len(doc.text)),
            text=doc.text,
        )
    ]
    cit_res = citation_eval.evaluate(
        retrieved_documents=[doc],
        citations=citations,
        grounding=grounding,
    )
    # Because doc contradicts the claim, citation precision and accuracy must be 0.0
    assert cit_res.citation_accuracy_score == 0.0
    assert any(i.reason == "irrelevant" for i in cit_res.irrelevant_citations)


# 14. Custom Verifier pluggability
def test_custom_verifier_pluggability():
    class DummyCustomVerifier:
        def verify(self, *, claim: str, documents: list[RetrievedDocument]):
            return 0.99, "custom_doc", "custom_verified"

    evaluator = GroundingEvaluator(verifier=DummyCustomVerifier())
    res = evaluator.evaluate(
        retrieved_documents=[RetrievedDocument(id="d1", text="text")],
        generated_response="Any claim",
        claim_map={"c1": "Any claim"},
    )
    assert len(res.supported_claims) == 1
    assert res.supported_claims[0].support_score == 0.99
    assert res.supported_claims[0].doc_id == "custom_doc"
    assert res.supported_claims[0].reason == "custom_verified"


# 15. Latency & performance benchmark
def test_evaluation_latency_sub_millisecond():
    doc = RetrievedDocument(
        id="doc_perf",
        text="The quick brown fox jumps over the lazy dog in the sunny park.",
    )
    claim = "The quick brown fox jumps over the lazy dog."
    evaluator = GroundingEvaluator()

    start = time.perf_counter()
    iterations = 500
    for _ in range(iterations):
        evaluator.evaluate(
            retrieved_documents=[doc],
            generated_response=claim,
            claim_map={"c1": claim},
        )
    elapsed = time.perf_counter() - start
    avg_ms = (elapsed / iterations) * 1000.0
    # Must execute within 1ms per claim
    assert avg_ms < 1.0, f"Average latency was {avg_ms:.3f}ms, expected < 1.0ms"
