from __future__ import annotations

import pytest

from evalos.rag.citation import CitationEvaluator, CitationResult, CitationIssue
from evalos.rag.grounding import ClaimSupport, GroundingResult
from evalos.rag.retriever import CitationMapping, CitationSpan, RetrievedDocument


def test_regression_supported_claims_attribute_error():
    """
    Regression lock for AttributeError: 'ClaimSupport' object has no attribute 'claim_id'.
    Ensures that evaluating non-empty supported claims accesses external_claim_id / canonical_claim_id
    and reports missing citations without throwing an exception.
    """
    evaluator = CitationEvaluator()
    grounding = GroundingResult(
        grounding_score=0.9,
        supported_claims=[
            ClaimSupport(
                canonical_claim_id="canon_1",
                external_claim_id="ext_1",
                claim="The sky is blue.",
                support_score=0.95,
                support_type="supported",
            )
        ],
    )
    docs = [RetrievedDocument(id="doc_1", text="The sky is blue and clear.")]

    result = evaluator.evaluate(
        retrieved_documents=docs,
        citations=[],
        grounding=grounding,
    )

    assert isinstance(result, CitationResult)
    assert len(result.missing_citations) == 1
    assert result.missing_citations[0].claim_id == "ext_1"
    assert result.missing_citations[0].claim == "The sky is blue."
    assert result.missing_citations[0].reason == "missing"


def test_valid_citation_canonical_claim_id():
    """Valid citation associated with a canonical claim ID resolves and scores 1.0."""
    evaluator = CitationEvaluator()
    grounding = GroundingResult(
        grounding_score=1.0,
        supported_claims=[
            ClaimSupport(
                canonical_claim_id="canon_42",
                external_claim_id="ext_42",
                claim="Paris is the capital of France.",
                support_score=1.0,
                support_type="supported",
            )
        ],
    )
    doc_text = "Paris is the capital of France."
    docs = [RetrievedDocument(id="doc_1", text=doc_text)]
    citations = [
        CitationMapping(
            claim_id="canon_42",
            doc_id="doc_1",
            span=CitationSpan(start=0, end=len(doc_text)),
            text=doc_text,
        )
    ]

    result = evaluator.evaluate(
        retrieved_documents=docs,
        citations=citations,
        grounding=grounding,
    )

    assert result.citation_accuracy_score == 1.0
    assert result.citation_precision == 1.0
    assert len(result.missing_citations) == 0
    assert len(result.incorrect_citations) == 0


def test_valid_citation_external_claim_id():
    """Valid citation associated with an external claim ID resolves without missing-citation errors."""
    evaluator = CitationEvaluator()
    grounding = GroundingResult(
        grounding_score=1.0,
        supported_claims=[
            ClaimSupport(
                canonical_claim_id="canon_100",
                external_claim_id="claim_ext",
                claim="Water boils at 100 degrees Celsius.",
                support_score=1.0,
                support_type="supported",
            )
        ],
    )
    doc_text = "Water boils at 100 degrees Celsius."
    docs = [RetrievedDocument(id="doc_1", text=doc_text)]
    citations = [
        CitationMapping(
            claim_id="claim_ext",
            doc_id="doc_1",
            span=CitationSpan(start=0, end=len(doc_text)),
            text=doc_text,
        )
    ]

    result = evaluator.evaluate(
        retrieved_documents=docs,
        citations=citations,
        grounding=grounding,
    )

    assert result.citation_accuracy_score == 1.0
    assert len(result.missing_citations) == 0
    assert len(result.incorrect_citations) == 0


def test_canonical_and_external_differ():
    """When canonical and external IDs differ, both resolve the claim text and don't fail."""
    evaluator = CitationEvaluator()
    grounding = GroundingResult(
        grounding_score=1.0,
        supported_claims=[
            ClaimSupport(
                canonical_claim_id="hash_abc123",
                external_claim_id="user_claim_9",
                claim="Photosynthesis produces glucose and oxygen.",
                support_score=0.9,
                support_type="supported",
            )
        ],
    )
    doc_text = "Photosynthesis produces glucose and oxygen."
    docs = [RetrievedDocument(id="doc_bio", text=doc_text)]

    # Citation using hash_abc123
    citations_canonical = [
        CitationMapping(
            claim_id="hash_abc123",
            doc_id="doc_bio",
            span=CitationSpan(start=0, end=len(doc_text)),
            text=doc_text,
        )
    ]
    res_canon = evaluator.evaluate(
        retrieved_documents=docs,
        citations=citations_canonical,
        grounding=grounding,
    )
    assert res_canon.citation_accuracy_score == 1.0
    assert len(res_canon.missing_citations) == 0

    # Citation using user_claim_9
    citations_external = [
        CitationMapping(
            claim_id="user_claim_9",
            doc_id="doc_bio",
            span=CitationSpan(start=0, end=len(doc_text)),
            text=doc_text,
        )
    ]
    res_ext = evaluator.evaluate(
        retrieved_documents=docs,
        citations=citations_external,
        grounding=grounding,
    )
    assert res_ext.citation_accuracy_score == 1.0
    assert len(res_ext.missing_citations) == 0


def test_unsupported_claim_not_reported_as_missing_citation():
    """Unsupported claims do not mandate citations and must not trigger missing-citation issues."""
    evaluator = CitationEvaluator()
    grounding = GroundingResult(
        grounding_score=0.0,
        unsupported_claims=[
            ClaimSupport(
                canonical_claim_id="canon_unsupported",
                external_claim_id="ext_unsupported",
                claim="The moon is made of green cheese.",
                support_score=0.05,
                support_type="unsupported",
            )
        ],
    )
    docs = [RetrievedDocument(id="doc_1", text="Scientific facts about astronomy.")]

    result = evaluator.evaluate(
        retrieved_documents=docs,
        citations=[],
        grounding=grounding,
    )

    assert len(result.missing_citations) == 0
    # No citations provided and no supported claims requiring citations
    assert result.citation_accuracy_score == 1.0


def test_unsupported_claim_with_irrelevant_citation():
    """When a citation is provided for an unsupported claim with irrelevant doc text, it is flagged."""
    evaluator = CitationEvaluator(support_threshold=0.6)
    grounding = GroundingResult(
        grounding_score=0.0,
        unsupported_claims=[
            ClaimSupport(
                canonical_claim_id="canon_unsupported",
                external_claim_id="ext_unsupported",
                claim="The moon is made of green cheese.",
                support_score=0.05,
                support_type="unsupported",
            )
        ],
    )
    doc_text = "Water is composed of hydrogen and oxygen molecules."
    docs = [RetrievedDocument(id="doc_irrelevant", text=doc_text)]
    citations = [
        CitationMapping(
            claim_id="ext_unsupported",
            doc_id="doc_irrelevant",
            span=CitationSpan(start=0, end=len(doc_text)),
            text=doc_text,
        )
    ]

    result = evaluator.evaluate(
        retrieved_documents=docs,
        citations=citations,
        grounding=grounding,
    )

    assert result.citation_accuracy_score == 0.0
    assert any(issue.reason == "irrelevant" for issue in result.irrelevant_citations)
    assert any(issue.reason == "no_support" for issue in result.incorrect_citations)


def test_empty_claim_collection():
    """Empty claim collection and citations evaluates to baseline score 1.0 with no issues."""
    evaluator = CitationEvaluator()
    grounding = GroundingResult(grounding_score=1.0)
    result = evaluator.evaluate(
        retrieved_documents=[],
        citations=[],
        grounding=grounding,
    )
    assert result.citation_accuracy_score == 1.0
    assert result.citation_precision == 1.0
    assert result.missing_citations == []
    assert result.incorrect_citations == []
    assert result.irrelevant_citations == []
    assert result.over_cited_references == []


def test_unknown_claim_id():
    """Citation referencing a claim_id absent from claim_lookup is flagged as unknown_claim_id."""
    evaluator = CitationEvaluator()
    doc_text = "Some document text."
    docs = [RetrievedDocument(id="doc_1", text=doc_text)]
    citations = [
        CitationMapping(
            claim_id="non_existent_claim",
            doc_id="doc_1",
            span=CitationSpan(start=0, end=len(doc_text)),
            text=doc_text,
        )
    ]
    grounding = GroundingResult(grounding_score=0.0)

    result = evaluator.evaluate(
        retrieved_documents=docs,
        citations=citations,
        grounding=grounding,
    )

    reasons = [issue.reason for issue in result.incorrect_citations]
    assert "unknown_claim_id" in reasons
    assert any(issue.claim_id == "non_existent_claim" for issue in result.incorrect_citations)


def test_missing_document_id():
    """Citation referencing a doc_id missing from retrieved_documents is flagged as missing_doc."""
    evaluator = CitationEvaluator()
    grounding = GroundingResult(
        grounding_score=1.0,
        supported_claims=[
            ClaimSupport(
                canonical_claim_id="c1",
                external_claim_id="e1",
                claim="Known claim",
                support_score=1.0,
                support_type="supported",
            )
        ],
    )
    citations = [
        CitationMapping(
            claim_id="e1",
            doc_id="missing_doc_id",
            span=CitationSpan(start=0, end=5),
            text="hello",
        )
    ]

    result = evaluator.evaluate(
        retrieved_documents=[],
        citations=citations,
        grounding=grounding,
    )

    reasons = [issue.reason for issue in result.incorrect_citations]
    assert "missing_doc" in reasons
    assert any(issue.doc_id == "missing_doc_id" for issue in result.incorrect_citations)


def test_span_out_of_bounds():
    """Citation with span boundaries exceeding doc_text length is flagged as span_out_of_bounds."""
    evaluator = CitationEvaluator()
    doc_text = "Short text"
    docs = [RetrievedDocument(id="doc_1", text=doc_text)]
    grounding = GroundingResult(
        grounding_score=1.0,
        supported_claims=[
            ClaimSupport(
                canonical_claim_id="c1",
                external_claim_id="e1",
                claim="Short text",
                support_score=1.0,
                support_type="supported",
            )
        ],
    )
    citations = [
        CitationMapping(
            claim_id="e1",
            doc_id="doc_1",
            span=CitationSpan(start=0, end=500),  # Exceeds len(doc_text) == 10
            text="Short text",
        )
    ]

    result = evaluator.evaluate(
        retrieved_documents=docs,
        citations=citations,
        grounding=grounding,
    )

    reasons = [issue.reason for issue in result.incorrect_citations]
    assert "span_out_of_bounds" in reasons


def test_span_text_mismatch():
    """Citation whose span substring does not match mapping.text is flagged as span_text_mismatch."""
    evaluator = CitationEvaluator()
    doc_text = "Alpha Beta Gamma"
    docs = [RetrievedDocument(id="doc_1", text=doc_text)]
    grounding = GroundingResult(
        grounding_score=1.0,
        supported_claims=[
            ClaimSupport(
                canonical_claim_id="c1",
                external_claim_id="e1",
                claim="Alpha Beta Gamma",
                support_score=1.0,
                support_type="supported",
            )
        ],
    )
    # Span 0..5 is "Alpha", but claimed text is "Omega"
    citations = [
        CitationMapping(
            claim_id="e1",
            doc_id="doc_1",
            span=CitationSpan(start=0, end=5),
            text="Omega",
        )
    ]

    result = evaluator.evaluate(
        retrieved_documents=docs,
        citations=citations,
        grounding=grounding,
    )

    reasons = [issue.reason for issue in result.incorrect_citations]
    assert "span_text_mismatch" in reasons


def test_multiple_claims_and_over_cited_detection():
    """Multiple claims and multiple citations, verifying over_cited detection when max_docs exceeded."""
    evaluator = CitationEvaluator(max_docs_per_claim=2)
    doc_a = RetrievedDocument(id="doc_a", text="Facts about claim one.")
    doc_b = RetrievedDocument(id="doc_b", text="More facts about claim one.")
    doc_c = RetrievedDocument(id="doc_c", text="Extra facts about claim one.")
    doc_d = RetrievedDocument(id="doc_d", text="Facts about claim two.")

    grounding = GroundingResult(
        grounding_score=1.0,
        supported_claims=[
            ClaimSupport(
                canonical_claim_id="c1",
                external_claim_id="e1",
                claim="Facts about claim one.",
                support_score=1.0,
                support_type="supported",
            ),
            ClaimSupport(
                canonical_claim_id="c2",
                external_claim_id="e2",
                claim="Facts about claim two.",
                support_score=1.0,
                support_type="supported",
            ),
        ],
    )

    # 3 citations for e1 (exceeds max_docs_per_claim=2), 1 citation for e2
    citations = [
        CitationMapping(claim_id="e1", doc_id="doc_a", span=CitationSpan(start=0, end=22), text="Facts about claim one."),
        CitationMapping(claim_id="e1", doc_id="doc_b", span=CitationSpan(start=0, end=27), text="More facts about claim one."),
        CitationMapping(claim_id="e1", doc_id="doc_c", span=CitationSpan(start=0, end=28), text="Extra facts about claim one."),
        CitationMapping(claim_id="e2", doc_id="doc_d", span=CitationSpan(start=0, end=22), text="Facts about claim two."),
    ]

    result = evaluator.evaluate(
        retrieved_documents=[doc_a, doc_b, doc_c, doc_d],
        citations=citations,
        grounding=grounding,
    )

    assert len(result.over_cited_references) == 1
    assert result.over_cited_references[0].claim_id == "e1"
    assert result.over_cited_references[0].reason == "over_cited"
    assert len(result.missing_citations) == 0
