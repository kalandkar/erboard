from __future__ import annotations

from collections.abc import Sequence

from erb.core.findings import FindingCategory
from erb.synthesis.models import ReviewSynthesis, SourceFinding


class SynthesisValidationError(ValueError):
    """Raised when review synthesis fails structural or integrity validation."""


class SynthesisValidator:
    """Validate synthesized review output against original specialist findings."""

    def validate(
        self,
        synthesis: ReviewSynthesis,
        source_findings: Sequence[SourceFinding],
    ) -> None:
        """Verify that synthesis preserves all source evidence and does not invent findings.

        Raises:
            SynthesisValidationError: If any synthesis invariant is violated.
        """
        source_map: dict[str, SourceFinding] = {sf.id: sf for sf in source_findings}

        # 1. Empty source findings must produce empty synthesized findings
        if not source_findings:
            if synthesis.findings:
                raise SynthesisValidationError(
                    "Synthesis produced findings when no source findings were supplied.",
                )
            return

        # 2. Synthesized finding count cannot exceed source finding count
        if len(synthesis.findings) > len(source_findings):
            raise SynthesisValidationError(
                f"Synthesized finding count ({len(synthesis.findings)}) exceeds "
                f"source finding count ({len(source_findings)}). "
                "Synthesis must not invent findings.",
            )

        referenced_source_ids: set[str] = set()

        for idx, finding in enumerate(synthesis.findings):
            # 3. No synthesized finding has zero source findings
            if not finding.finding_ids:
                raise SynthesisValidationError(
                    f"Synthesized finding {idx} ('{finding.title}') has zero source finding IDs.",
                )

            # 4. Every referenced source finding must exist
            for fid in finding.finding_ids:
                if fid not in source_map:
                    raise SynthesisValidationError(
                        f"Synthesized finding {idx} ('{finding.title}') references "
                        f"nonexistent source finding ID '{fid}'.",
                    )
                referenced_source_ids.add(fid)

            # 5. Category must be a known FindingCategory and match referenced source categories
            if not isinstance(finding.category, FindingCategory):
                try:
                    cat = FindingCategory(finding.category)
                except ValueError as err:
                    raise SynthesisValidationError(
                        f"Synthesized finding {idx} ('{finding.title}') uses "
                        f"unknown category '{finding.category}'.",
                    ) from err
            else:
                cat = finding.category

            source_categories = {
                source_map[fid].category for fid in finding.finding_ids if fid in source_map
            }
            if cat not in source_categories and cat != FindingCategory.GENERAL:
                raise SynthesisValidationError(
                    f"Synthesized finding {idx} ('{finding.title}') uses category "
                    f"'{cat}', which is not present in its referenced source findings.",
                )

            # 6. No fabricated evidence IDs
            allowed_evidence: set[str] = {
                ev_id
                for fid in finding.finding_ids
                if fid in source_map
                for ev_id in source_map[fid].evidence_ids
            }

            for ev_id in finding.evidence_ids:
                if ev_id not in allowed_evidence:
                    raise SynthesisValidationError(
                        f"Synthesized finding {idx} ('{finding.title}') contains "
                        f"fabricated evidence ID '{ev_id}' not present in "
                        "referenced source findings.",
                    )

        # 7. No source finding disappears accidentally unless explicitly merged
        missing_source_ids = set(source_map.keys()) - referenced_source_ids
        if missing_source_ids:
            missing_formatted = ", ".join(sorted(missing_source_ids))
            raise SynthesisValidationError(
                "Source findings were dropped without being merged into synthesis: "
                f"{missing_formatted}.",
            )

        # 8. Themes must only reference existing findings
        for t_idx, theme in enumerate(synthesis.themes):
            for fid in theme.finding_ids:
                if fid not in source_map:
                    raise SynthesisValidationError(
                        f"Theme {t_idx} ('{theme.title}') references "
                        f"nonexistent finding ID '{fid}'.",
                    )
