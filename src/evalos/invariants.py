from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from evalos.rag.grounding import DeterministicGroundingVerifier, _split_sentences
from evalos.rag.retriever import CitationMapping, RetrievedDocument
from evalos.repair import extract_citations
from evalos.types import Criterion, EvaluationResult, Section


class RollbackDecision(BaseModel):
    action: Literal["accept", "reject", "rollback"]
    reason: str
    score_before: float
    score_after: float
    violated_invariants: list[str] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)


class ReliabilityInvariantChecker:
    """
    Enforces deterministic reliability invariants during the selective repair loop.

    Guarantees:
    1. Score improvement alone can NEVER override hard invariant failures.
    2. Locked and unaffected sections must remain uncorrupted.
    3. No newly introduced grounding contradictions or numeric mismatches.
    4. Valid citations must not be stripped or point to invalid document IDs.
    5. Structured outputs/schemas must not be corrupted.
    6. Critical criteria cannot regress.
    7. Score degradation is rejected unless explicitly permitted.
    """

    def __init__(self, grounding_verifier: DeterministicGroundingVerifier | None = None) -> None:
        self._grounding_verifier = grounding_verifier or DeterministicGroundingVerifier()

    def check_section_integrity(
        self,
        sections: list[Section],
        repaired_text: str,
        locked_sections: set[str] | None = None,
    ) -> tuple[bool, list[str]]:
        """Verifies that locked sections were not mutated."""
        if not locked_sections:
            return True, []

        violations: list[str] = []
        for s in sections:
            if s.id in locked_sections:
                # The locked section text must be found intact in repaired text
                if s.text not in repaired_text:
                    violations.append(f"locked_section_{s.id}_modified")
        return len(violations) == 0, violations

    def check_critical_criteria(
        self,
        current_eval: EvaluationResult,
        new_eval: EvaluationResult,
        criteria: list[Criterion],
    ) -> tuple[bool, list[str]]:
        """Verifies that high/critical severity criteria have not regressed."""
        critical_names = {
            c.name
            for c in criteria
            if getattr(c, "severity", "medium") in ("critical", "high")
        }
        if not critical_names:
            return True, []

        passed_before = {
            r.name
            for r in current_eval.results
            if r.passed and r.name in critical_names
        }
        failed_after = {
            r.name
            for r in new_eval.results
            if not r.passed and r.name in critical_names
        }

        regressions = passed_before.intersection(failed_after)
        violations = [f"critical_criterion_regressed:{name}" for name in regressions]
        return len(violations) == 0, violations

    def check_grounding_invariants(
        self,
        repaired_text: str,
        retrieved_documents: list[RetrievedDocument] | None = None,
    ) -> tuple[bool, list[str]]:
        """Detects contradictions, numeric discrepancies, or ungrounded entities in repaired text."""
        if not retrieved_documents:
            return True, []

        sentences = _split_sentences(repaired_text)
        violations: list[str] = []

        for sent in sentences:
            if len(sent.split()) < 3:
                continue
            score, doc_id, reason = self._grounding_verifier.verify(
                claim=sent,
                documents=retrieved_documents,
            )
            if score == 0.0 and reason in ("contradiction", "numeric_mismatch", "entity_mismatch"):
                violations.append(f"grounding_violation:{reason}:{sent[:50]}")

        return len(violations) == 0, violations

    def check_citation_invariants(
        self,
        original_text: str,
        repaired_text: str,
        retrieved_documents: list[RetrievedDocument] | None = None,
        citations: list[CitationMapping] | None = None,
    ) -> tuple[bool, list[str]]:
        """Verifies that existing valid citations were not stripped and new citations are valid."""
        orig_citations = set(extract_citations(original_text))
        repaired_citations = set(extract_citations(repaired_text))
        violations: list[str] = []

        # 1. Check for stripped citations
        stripped = orig_citations - repaired_citations
        if stripped:
            violations.append(f"citations_stripped:{','.join(sorted(stripped))}")

        # 2. Check for invalid citation IDs if retrieved_documents are provided
        if retrieved_documents:
            valid_doc_ids = {doc.id for doc in retrieved_documents}
            for cit in repaired_citations:
                # Match [doc:ID] or [ID]
                match = re.match(r"\[(?:doc:)?([\w\-]+)\]", cit)
                if match:
                    cid = match.group(1)
                    if cid.isdigit():
                        # numeric index 1-based check
                        idx = int(cid)
                        if idx < 1 or idx > len(retrieved_documents):
                            violations.append(f"invalid_citation_index:{cit}")
                    elif cid not in valid_doc_ids:
                        violations.append(f"unknown_citation_target:{cit}")

        return len(violations) == 0, violations

    def check_schema_invariants(
        self,
        original_text: str,
        repaired_text: str,
    ) -> tuple[bool, list[str]]:
        """Verifies schema integrity (e.g. JSON validity or non-empty content)."""
        violations: list[str] = []
        if not repaired_text.strip():
            violations.append("empty_repaired_text")
            return False, violations

        # If original text was valid JSON, repaired text must also be valid JSON
        orig_is_json = False
        try:
            json.loads(original_text.strip())
            orig_is_json = True
        except Exception:
            orig_is_json = False

        if orig_is_json:
            try:
                json.loads(repaired_text.strip())
            except Exception as exc:
                violations.append(f"broken_json_schema:{str(exc)}")

        return len(violations) == 0, violations

    def evaluate_repair(
        self,
        *,
        original_text: str,
        repaired_text: str,
        current_eval: EvaluationResult,
        new_eval: EvaluationResult,
        criteria: list[Criterion],
        sections: list[Section],
        retrieved_documents: list[RetrievedDocument] | None = None,
        citations: list[CitationMapping] | None = None,
        locked_sections: set[str] | None = None,
        min_improvement: float = 0.005,
        allow_score_degradation: bool = False,
        enforce_grounding: bool = True,
        enforce_citations: bool = True,
        enforce_schema: bool = True,
        enforce_critical: bool = True,
    ) -> RollbackDecision:
        """
        Executes complete invariant evaluation.
        Hard invariant violations trigger immediate ROLLBACK regardless of score.
        """
        all_violations: list[str] = []

        # 1. Section integrity
        sec_ok, sec_viols = self.check_section_integrity(sections, repaired_text, locked_sections)
        if not sec_ok:
            all_violations.extend(sec_viols)

        # 2. Critical criteria regression
        if enforce_critical:
            crit_ok, crit_viols = self.check_critical_criteria(current_eval, new_eval, criteria)
            if not crit_ok:
                all_violations.extend(crit_viols)

        # 3. Grounding invariant
        if enforce_grounding:
            ground_ok, ground_viols = self.check_grounding_invariants(repaired_text, retrieved_documents)
            if not ground_ok:
                all_violations.extend(ground_viols)

        # 4. Citation integrity
        if enforce_citations:
            cit_ok, cit_viols = self.check_citation_invariants(
                original_text, repaired_text, retrieved_documents, citations
            )
            if not cit_ok:
                all_violations.extend(cit_viols)

        # 5. Schema integrity
        if enforce_schema:
            schema_ok, schema_viols = self.check_schema_invariants(original_text, repaired_text)
            if not schema_ok:
                all_violations.extend(schema_viols)

        # If any hard invariant was violated -> ROLLBACK immediately!
        if all_violations:
            primary_reason = all_violations[0].split(":")[0]
            return RollbackDecision(
                action="rollback",
                reason=primary_reason,
                score_before=current_eval.weighted_score,
                score_after=new_eval.weighted_score,
                violated_invariants=all_violations,
                details={"violation_count": len(all_violations)},
            )

        # 6. Score degradation check
        if new_eval.weighted_score < current_eval.weighted_score and not allow_score_degradation:
            return RollbackDecision(
                action="rollback",
                reason="repair_degraded_score",
                score_before=current_eval.weighted_score,
                score_after=new_eval.weighted_score,
                violated_invariants=["score_degraded"],
                details={
                    "delta": new_eval.weighted_score - current_eval.weighted_score,
                },
            )

        # 7. Minimum improvement check
        if new_eval.weighted_score < current_eval.weighted_score + min_improvement:
            return RollbackDecision(
                action="reject",
                reason="insufficient_improvement",
                score_before=current_eval.weighted_score,
                score_after=new_eval.weighted_score,
                violated_invariants=[],
                details={
                    "delta": new_eval.weighted_score - current_eval.weighted_score,
                    "min_required": min_improvement,
                },
            )

        # 8. All checks passed -> ACCEPT
        return RollbackDecision(
            action="accept",
            reason="all_invariants_satisfied",
            score_before=current_eval.weighted_score,
            score_after=new_eval.weighted_score,
            violated_invariants=[],
            details={
                "delta": new_eval.weighted_score - current_eval.weighted_score,
            },
        )
