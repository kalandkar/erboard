from erboard.core.agent import AgentResult
from erboard.core.findings import Finding, FindingCategory
from erboard.core.validation import FindingValidationError


class FindingValidator:
    """Perform deterministic validation of agent findings."""

    def validate(
        self,
        result: AgentResult,
        *,
        allowed_categories: frozenset[FindingCategory],
        allowed_evidence_ids: set[str],
    ) -> None:
        """Validate all findings in an agent result."""

        seen_titles: set[str] = set()

        for index, finding in enumerate(result.findings):
            self._validate_finding(
                finding,
                index=index,
                allowed_categories=allowed_categories,
                allowed_evidence_ids=allowed_evidence_ids,
                seen_titles=seen_titles,
            )

    def _validate_finding(
        self,
        finding: Finding,
        *,
        index: int,
        allowed_categories: frozenset[FindingCategory],
        allowed_evidence_ids: set[str],
        seen_titles: set[str],
    ) -> None:
        if finding.category not in allowed_categories:
            raise FindingValidationError(
                f"Finding {index} uses category "
                f"'{finding.category}', which is not allowed for this agent.",
            )

        if not finding.evidence_ids:
            raise FindingValidationError(
                f"Finding {index} has no evidence IDs.",
            )

        normalized_title = finding.title.strip().casefold()

        if normalized_title in seen_titles:
            raise FindingValidationError(
                f"Duplicate finding title: '{finding.title}'.",
            )

        seen_titles.add(normalized_title)

        seen_evidence_ids: set[str] = set()

        for evidence_id in finding.evidence_ids:
            if evidence_id in seen_evidence_ids:
                raise FindingValidationError(
                    f"Finding {index} contains duplicate evidence ID: '{evidence_id}'.",
                )

            seen_evidence_ids.add(evidence_id)

            if evidence_id not in allowed_evidence_ids:
                raise FindingValidationError(
                    f"Finding {index} references evidence ID "
                    f"'{evidence_id}', which was not supplied to the agent.",
                )
