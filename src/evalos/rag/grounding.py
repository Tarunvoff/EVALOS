from __future__ import annotations

import re
from typing import Any, Protocol

from pydantic import BaseModel, Field

from evalos.rag.canonical import canonicalize_claims
from evalos.rag.dependency import ClaimDependency, apply_dependency_penalty, build_dependency_graph
from evalos.rag.retriever import CitationMapping, RetrievedDocument
from evalos.rag.schema import SCHEMA_VERSION, Provenance


class ClaimSupport(BaseModel):
    schema_version: str = SCHEMA_VERSION
    canonical_claim_id: str
    external_claim_id: str
    claim: str
    support_score: float
    doc_id: str | None = None
    support_type: str
    reason: str | None = None


class GroundingResult(BaseModel):
    schema_version: str = SCHEMA_VERSION
    grounding_score: float
    unsupported_claims: list[ClaimSupport] = Field(default_factory=list)
    supported_claims: list[ClaimSupport] = Field(default_factory=list)
    partial_claims: list[ClaimSupport] = Field(default_factory=list)
    citation_alignment_score: float = 0.0
    total_claims: int = 0
    claim_map: dict[str, str] = Field(default_factory=dict)
    canonical_claims: list[dict[str, str]] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Linguistic Invariants & Semantic Normalization
# ---------------------------------------------------------------------------

NEGATION_WORDS: set[str] = {
    "not", "never", "no", "none", "neither", "nor", "cannot", "cant",
    "wont", "doesnt", "didnt", "isnt", "arent", "wasnt", "werent",
    "without", "hardly", "barely", "prohibits", "prohibit", "rejects",
    "denies", "refuses", "disallows",
}

ANTONYM_PAIRS: set[tuple[str, str]] = {
    ("supports", "prohibits"),
    ("supported", "prohibited"),
    ("support", "prohibit"),
    ("allows", "forbids"),
    ("allowed", "forbidden"),
    ("enabled", "disabled"),
    ("enable", "disable"),
    ("increased", "decreased"),
    ("increase", "decrease"),
    ("rose", "fell"),
    ("growth", "decline"),
    ("grew", "shrank"),
    ("succeeded", "failed"),
    ("success", "failure"),
    ("true", "false"),
    ("present", "absent"),
    ("online", "offline"),
}

ANTONYMS: dict[str, str] = {}
for _w1, _w2 in ANTONYM_PAIRS:
    ANTONYMS[_w1] = _w2
    ANTONYMS[_w2] = _w1

SYNONYMS: dict[str, str] = {
    "manufactured": "produced",
    "manufacturing": "producing",
    "automobile": "vehicle",
    "automobiles": "vehicles",
    "car": "vehicle",
    "cars": "vehicles",
    "grew": "increased",
    "growth": "increase",
    "finished": "completed",
    "finish": "complete",
    "built": "constructed",
    "started": "launched",
    "commenced": "launched",
    "bought": "purchased",
}

STOPWORDS: set[str] = {
    "a", "an", "the", "and", "or", "in", "on", "at", "to", "for", "of",
    "with", "by", "from", "as", "is", "are", "was", "were", "it", "its",
    "that", "which", "this", "these", "those", "dr",
}


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _extract_numbers(text: str) -> set[str]:
    return set(re.findall(r"\b\d+(?:[\.,]\d+)?%?\b", text.lower()))


def _extract_entities(text: str) -> set[str]:
    words = re.findall(r"\b[A-Z][a-z]+\b", text)
    return {w.lower() for w in words if w.lower() not in STOPWORDS}


def _split_sentences(text: str) -> list[str]:
    chunks = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    return chunks or [text.strip()]


def _norm_content(tokens: list[str]) -> set[str]:
    res: set[str] = set()
    for t in tokens:
        if t in STOPWORDS or t in NEGATION_WORDS:
            continue
        res.add(SYNONYMS.get(t, t))
    return res


def verify_claim_support(
    claim: str,
    context: str,
    *,
    enable_invariants: bool = True,
) -> tuple[float, str | None]:
    """
    Evaluates whether context supports claim, checking negation, antonyms,
    numeric invariants, and normalized semantic overlap.
    Returns (score, reason).
    """
    c_tokens = _tokens(claim)
    if not c_tokens or not context.strip():
        return 0.0, "no_support"

    c_nums = _extract_numbers(claim)
    c_ent = _extract_entities(claim)
    c_neg = any(t in NEGATION_WORDS for t in c_tokens)
    c_norm = _norm_content(c_tokens)

    sentences = _split_sentences(context)
    best_score = 0.0
    best_reason: str | None = None
    has_contradiction = False
    has_numeric_mismatch = False
    has_entity_mismatch = False

    for s in sentences:
        s_tokens = _tokens(s)
        if not s_tokens:
            continue
        s_nums = _extract_numbers(s)
        s_ent = _extract_entities(s)
        s_neg = any(t in NEGATION_WORDS for t in s_tokens)
        s_norm = _norm_content(s_tokens)

        overlap_norm = len(c_norm & s_norm) / max(1, len(c_norm))
        antonym_hit = any(ANTONYMS.get(t) in s_tokens for t in c_tokens)

        if enable_invariants:
            # 1. Direct contradiction check (polarity flip or antonym conflict with subject overlap)
            if overlap_norm >= 0.40 and (c_neg != s_neg or antonym_hit):
                has_contradiction = True
                continue

            # 2. Numeric / Date mismatch check
            if c_nums and overlap_norm >= 0.35 and s_nums and not (c_nums & s_nums):
                has_numeric_mismatch = True
                continue

            # 3. Entity mismatch check
            if c_ent and overlap_norm >= 0.40 and s_ent and not (c_ent & s_ent):
                has_entity_mismatch = True
                continue

        # 4. Content overlap
        raw_overlap = len(set(c_tokens) & set(s_tokens)) / max(1, len(set(c_tokens)))
        score = max(raw_overlap, overlap_norm)

        # Boost if specific numbers match exactly
        if c_nums and c_nums.issubset(s_nums) and score >= 0.40:
            score = min(1.0, score + 0.15)

        if score > best_score:
            best_score = score
            if score >= 0.75:
                best_reason = None
            elif score >= 0.45:
                best_reason = "partial_support"
            else:
                best_reason = "no_support"

    if has_contradiction and best_score < 0.75:
        return 0.0, "contradiction"

    if has_numeric_mismatch and best_score < 0.75:
        return 0.0, "numeric_mismatch"

    if has_entity_mismatch and best_score < 0.75:
        return 0.0, "entity_mismatch"

    if best_score == 0.0 and best_reason is None:
        best_reason = "no_support"

    return best_score, best_reason


# ---------------------------------------------------------------------------
# Verifier Interface & Default Implementation
# ---------------------------------------------------------------------------

class GroundingVerifier(Protocol):
    def verify(
        self,
        *,
        claim: str,
        documents: list[RetrievedDocument],
    ) -> tuple[float, str | None, str | None]:
        """Verify claim against retrieved documents. Returns (score, doc_id, reason)."""
        ...


class DeterministicGroundingVerifier:
    def __init__(
        self,
        *,
        support_threshold: float = 0.75,
        partial_threshold: float = 0.45,
        enable_multi_source: bool = True,
        enable_invariants: bool = True,
    ) -> None:
        self._support_threshold = support_threshold
        self._partial_threshold = partial_threshold
        self._enable_multi_source = enable_multi_source
        self._enable_invariants = enable_invariants

    def verify(
        self,
        *,
        claim: str,
        documents: list[RetrievedDocument],
    ) -> tuple[float, str | None, str | None]:
        if not documents:
            return 0.0, None, "no_documents"

        best_score = 0.0
        best_doc: str | None = None
        best_reason: str | None = None
        contradicting_docs: list[str] = []
        supporting_docs: list[str] = []

        for doc in documents:
            score, reason = verify_claim_support(
                claim,
                doc.text,
                enable_invariants=self._enable_invariants,
            )
            if reason == "contradiction":
                contradicting_docs.append(doc.id)
            elif score >= self._support_threshold:
                supporting_docs.append(doc.id)

            if score > best_score:
                best_score = score
                best_doc = doc.id
                best_reason = reason
            elif best_score == 0.0 and reason in ("contradiction", "numeric_mismatch", "entity_mismatch"):
                best_doc = doc.id
                best_reason = reason

        # If ANY document directly contradicts the claim, reject
        if contradicting_docs:
            return 0.0, contradicting_docs[0], "contradiction"

        # Multi-source evidence pooling: if single doc is only partial and multi-source enabled
        if (
            self._enable_multi_source
            and best_score < self._support_threshold
            and len(documents) > 1
        ):
            c_tokens = _tokens(claim)
            c_norm = _norm_content(c_tokens)
            c_nums = _extract_numbers(claim)
            c_ent = _extract_entities(claim)

            pooled_norm: set[str] = set()
            pooled_nums: set[str] = set()
            pooled_ent: set[str] = set()

            for doc in documents:
                d_tokens = _tokens(doc.text)
                pooled_norm.update(_norm_content(d_tokens))
                pooled_nums.update(_extract_numbers(doc.text))
                pooled_ent.update(_extract_entities(doc.text))

            valid_invariants = True
            if c_nums and not c_nums.issubset(pooled_nums):
                valid_invariants = False
            if c_ent and not c_ent.issubset(pooled_ent):
                valid_invariants = False

            if valid_invariants:
                pooled_overlap = len(c_norm & pooled_norm) / max(1, len(c_norm))
                if pooled_overlap >= self._support_threshold:
                    best_score = pooled_overlap
                    best_doc = "multi_source"
                    best_reason = "multi_source_support"

        return best_score, best_doc, best_reason


# ---------------------------------------------------------------------------
# Grounding Evaluator
# ---------------------------------------------------------------------------

class GroundingEvaluator:
    def __init__(
        self,
        *,
        support_threshold: float = 0.75,
        partial_threshold: float = 0.45,
        citation_threshold: float = 0.6,
        verifier: GroundingVerifier | None = None,
        enable_multi_source: bool = True,
        enable_invariants: bool = True,
    ) -> None:
        self._support_threshold = support_threshold
        self._partial_threshold = partial_threshold
        self._citation_threshold = citation_threshold
        self._verifier: GroundingVerifier = verifier or DeterministicGroundingVerifier(
            support_threshold=support_threshold,
            partial_threshold=partial_threshold,
            enable_multi_source=enable_multi_source,
            enable_invariants=enable_invariants,
        )

    def evaluate(
        self,
        *,
        retrieved_documents: list[RetrievedDocument],
        generated_response: str,
        citations: list[CitationMapping] | None = None,
        claim_map: dict[str, str] | None = None,
        dependencies: list[dict[str, object]] | None = None,
    ) -> GroundingResult:
        claims = _extract_claims(generated_response)
        resolved_map = claim_map or _build_claim_map(claims)
        canonical = canonicalize_claims(
            claim_map=resolved_map,
            provided_order=sorted(resolved_map.keys()),
            provenance=Provenance(origin="generated"),
        )
        canonical_lookup = {item.external_claim_id: item.canonical_claim_id for item in canonical}
        canonical_reverse = {value: key for key, value in canonical_lookup.items()}
        supported: list[ClaimSupport] = []
        partial: list[ClaimSupport] = []
        unsupported: list[ClaimSupport] = []

        for claim_id, claim in resolved_map.items():
            canonical_id = canonical_lookup.get(claim_id, claim_id)
            best_score, best_doc, reason = self._verifier.verify(
                claim=claim,
                documents=retrieved_documents,
            )
            if best_score >= self._support_threshold:
                supported.append(
                    ClaimSupport(
                        canonical_claim_id=canonical_id,
                        external_claim_id=claim_id,
                        claim=claim,
                        support_score=best_score,
                        doc_id=best_doc,
                        support_type="supported",
                        reason=reason,
                    )
                )
            elif best_score >= self._partial_threshold:
                partial.append(
                    ClaimSupport(
                        canonical_claim_id=canonical_id,
                        external_claim_id=claim_id,
                        claim=claim,
                        support_score=best_score,
                        doc_id=best_doc,
                        support_type="partial",
                        reason=reason or "partial_support",
                    )
                )
            else:
                unsupported.append(
                    ClaimSupport(
                        canonical_claim_id=canonical_id,
                        external_claim_id=claim_id,
                        claim=claim,
                        support_score=best_score,
                        doc_id=best_doc,
                        support_type="unsupported",
                        reason=reason or "no_support",
                    )
                )

        if dependencies:
            normalized_deps = [ClaimDependency.model_validate(item) for item in dependencies]
            normalized_deps = _normalize_dependency_ids(normalized_deps, canonical_reverse)
            score_map = {item.external_claim_id: item.support_score for item in supported + partial + unsupported}
            graph = build_dependency_graph(normalized_deps)
            adjusted = apply_dependency_penalty(base_scores=score_map, graph=graph)
            supported, partial, unsupported = _reclassify_support(
                supported,
                partial,
                unsupported,
                adjusted,
                self._support_threshold,
                self._partial_threshold,
            )

        total = len(resolved_map)
        score = _weighted_score(len(supported), len(partial), len(unsupported))
        citation_alignment = _citation_alignment(
            citations or [], resolved_map, retrieved_documents, self._citation_threshold
        )

        return GroundingResult(
            grounding_score=score,
            unsupported_claims=unsupported,
            supported_claims=supported,
            partial_claims=partial,
            citation_alignment_score=citation_alignment,
            total_claims=total,
            claim_map=resolved_map,
            canonical_claims=[
                {
                    "canonical_claim_id": item.canonical_claim_id,
                    "external_claim_id": item.external_claim_id,
                    "internal_claim_index": str(item.internal_claim_index),
                }
                for item in canonical
            ],
        )


def _extract_claims(text: str) -> list[str]:
    sentences = [chunk.strip() for chunk in re.split(r"(?<=[.!?])\s+", text) if chunk.strip()]
    claims: list[str] = []
    for sentence in sentences:
        if _looks_factual(sentence):
            claims.append(sentence)
    return claims


def _build_claim_map(claims: list[str]) -> dict[str, str]:
    return {f"claim_{index}": claim for index, claim in enumerate(claims, start=1)}


def _looks_factual(sentence: str) -> bool:
    if re.search(r"\b\d+\b", sentence):
        return True
    if re.search(r"\b(is|are|was|were|has|have|contains|includes)\b", sentence, re.IGNORECASE):
        return True
    if re.search(r"\b[A-Z][a-z]+\b", sentence):
        return True
    return False


def _best_support(claim: str, documents: list[RetrievedDocument]) -> tuple[float, str | None]:
    verifier = DeterministicGroundingVerifier()
    score, doc_id, _ = verifier.verify(claim=claim, documents=documents)
    return score, doc_id


def _support_score(claim: str, context: str) -> float:
    score, _ = verify_claim_support(claim, context)
    return score


def _weighted_score(supported: int, partial: int, unsupported: int) -> float:
    total = supported + partial + unsupported
    if total == 0:
        return 1.0
    return (supported + 0.5 * partial) / max(1, total)


def _citation_alignment(
    citations: list[CitationMapping],
    claim_map: dict[str, str],
    documents: list[RetrievedDocument],
    threshold: float,
) -> float:
    if not citations:
        return 0.0
    doc_lookup = {doc.id: doc.text for doc in documents}
    aligned = 0
    for mapping in citations:
        claim = claim_map.get(mapping.claim_id)
        if not claim:
            continue
        hit = False
        doc_text = doc_lookup.get(mapping.doc_id)
        if doc_text and _support_score(claim, doc_text) >= threshold:
            hit = True
        if hit:
            aligned += 1
    return aligned / max(1, len(citations))


def _reclassify_support(
    supported: list[ClaimSupport],
    partial: list[ClaimSupport],
    unsupported: list[ClaimSupport],
    adjusted: dict[str, float],
    support_threshold: float,
    partial_threshold: float,
) -> tuple[list[ClaimSupport], list[ClaimSupport], list[ClaimSupport]]:
    by_id = {
        item.external_claim_id: item for item in supported + partial + unsupported
    }
    next_supported: list[ClaimSupport] = []
    next_partial: list[ClaimSupport] = []
    next_unsupported: list[ClaimSupport] = []
    for claim_id, item in by_id.items():
        score = adjusted.get(claim_id, item.support_score)
        item.support_score = score
        if score >= support_threshold:
            item.support_type = "supported"
            item.reason = None
            next_supported.append(item)
        elif score >= partial_threshold:
            item.support_type = "partial"
            item.reason = "dependency_penalty" if item.reason is None else item.reason
            next_partial.append(item)
        else:
            item.support_type = "unsupported"
            item.reason = "dependency_penalty" if item.reason is None else item.reason
            next_unsupported.append(item)
    return next_supported, next_partial, next_unsupported


def _normalize_dependency_ids(
    dependencies: list[ClaimDependency],
    canonical_reverse: dict[str, str],
) -> list[ClaimDependency]:
    normalized: list[ClaimDependency] = []
    for dep in dependencies:
        claim_id = canonical_reverse.get(dep.claim_id, dep.claim_id)
        parents = [canonical_reverse.get(parent, parent) for parent in dep.depends_on]
        normalized.append(ClaimDependency(claim_id=claim_id, depends_on=parents))
    return normalized
