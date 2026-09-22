from pathlib import Path

from erb.core.agent import AgentResult
from erb.core.findings import (
    EvidenceReference,
    Finding,
    FindingCategory,
)
from erb.core.validation import FindingValidationError


class FindingValidator:
    """Perform deterministic validation of agent findings."""

    def validate(
        self,
        result: AgentResult,
        *,
        repository_path: str | Path,
        allowed_categories: frozenset[FindingCategory],
        evidence_sources: set[str] | None = None,
    ) -> None:
        """Validate all findings in an agent result."""

        seen_titles: set[str] = set()

        for index, finding in enumerate(result.findings):
            self._validate_finding(
                finding,
                index=index,
                repository_path=repository_path,
                allowed_categories=allowed_categories,
                evidence_sources=evidence_sources,
                seen_titles=seen_titles,
            )

    def _validate_finding(
        self,
        finding: Finding,
        *,
        index: int,
        repository_path: str | Path,
        allowed_categories: frozenset[FindingCategory],
        evidence_sources: set[str] | None,
        seen_titles: set[str],
    ) -> None:
        if finding.category not in allowed_categories:
            raise FindingValidationError(
                f"Finding {index} uses category "
                f"'{finding.category}', which is not allowed for this agent.",
            )

        if not finding.evidence:
            raise FindingValidationError(
                f"Finding {index} has no evidence.",
            )

        normalized_title = finding.title.strip().casefold()

        if normalized_title in seen_titles:
            raise FindingValidationError(
                f"Duplicate finding title: '{finding.title}'.",
            )

        seen_titles.add(normalized_title)

        for evidence_index, evidence in enumerate(finding.evidence):
            self._validate_evidence(
                evidence,
                finding_index=index,
                evidence_index=evidence_index,
                repository_path=repository_path,
                evidence_sources=evidence_sources,
            )

    def _validate_evidence(
        self,
        evidence: EvidenceReference,
        *,
        finding_index: int,
        evidence_index: int,
        repository_path: str | Path,
        evidence_sources: set[str] | None,
    ) -> None:
        source = evidence.source.strip()

        if not source:
            raise FindingValidationError(
                f"Finding {finding_index} evidence {evidence_index} has an empty source.",
            )

        source_path = Path(source)

        if source_path.is_absolute():
            raise FindingValidationError(
                f"Finding {finding_index} evidence {evidence_index} must use "
                f"a repository-relative source path: '{source}'.",
            )

        if ".." in source_path.parts:
            raise FindingValidationError(
                f"Finding {finding_index} evidence {evidence_index} contains "
                f"parent-directory traversal: '{source}'.",
            )

        repository = Path(repository_path).resolve()
        resolved_source = (repository / source_path).resolve()

        try:
            resolved_source.relative_to(repository)
        except ValueError as exc:
            raise FindingValidationError(
                f"Finding {finding_index} evidence {evidence_index} points "
                f"outside the repository: '{source}'.",
            ) from exc

        if evidence.line_start is not None and evidence.line_start < 1:
            raise FindingValidationError(
                f"Finding {finding_index} evidence {evidence_index} has invalid line_start.",
            )

        if evidence.line_end is not None and evidence.line_end < 1:
            raise FindingValidationError(
                f"Finding {finding_index} evidence {evidence_index} has invalid line_end.",
            )

        if (
            evidence.line_start is not None
            and evidence.line_end is not None
            and evidence.line_start > evidence.line_end
        ):
            raise FindingValidationError(
                f"Finding {finding_index} evidence {evidence_index} has "
                "line_start greater than line_end.",
            )

        if evidence_sources is not None and source not in evidence_sources:
            raise FindingValidationError(
                f"Finding {finding_index} evidence {evidence_index} references "
                f"source '{source}', which was not supplied to the agent.",
            )
