from __future__ import annotations

import logging
import sys
from collections.abc import Sequence
from typing import Any

from erboard.core.agent import AgentResult
from erboard.core.findings import Finding
from erboard.llm.provider import LLMProvider
from erboard.llm.service import LLMService
from erboard.logging import get_logger, log_event
from erboard.synthesis.deduplication import (
    SEVERITY_ORDER,
    deduplicate_findings,
    merge_evidence_citations,
    synthesize_deterministically,
)
from erboard.synthesis.models import ReviewSynthesis, SourceFinding, SynthesizedFinding
from erboard.synthesis.prompt import SYNTHESIS_PROMPT

_logger = get_logger(__name__)


class ReviewSynthesisAgent:
    """Agent responsible for consolidating and deduplicating specialist findings."""

    name = "review-synthesis"

    def __init__(
        self,
        llm: LLMProvider | LLMService | None = None,
        *,
        llm_service: LLMService | None = None,
    ) -> None:
        provider = llm if llm is not None else llm_service
        self.llm = provider
        self.llm_service = provider

    def synthesize(
        self,
        findings: Sequence[SourceFinding] | Sequence[Finding] | Sequence[AgentResult] | Any,
    ) -> ReviewSynthesis:
        """Consolidate specialist findings into a coherent review synthesis."""
        source_findings = self._normalize_findings(findings)

        if not source_findings:
            return ReviewSynthesis(
                findings=[],
                themes=[],
                executive_summary=(
                    "No actionable findings were produced by the review specialists."
                ),
            )

        if self.llm is None:
            return synthesize_deterministically(source_findings)

        groups, alias_map = deduplicate_findings(source_findings)
        prompt = self._build_prompt(source_findings)

        try:
            try:
                raw_synthesis = self.llm.generate_structured(
                    system_prompt=SYNTHESIS_PROMPT,
                    user_prompt=prompt,
                    response_model=ReviewSynthesis,
                )
            except TypeError:
                raw_synthesis = self.llm.generate_structured(
                    f"{SYNTHESIS_PROMPT}\n\n{prompt}",
                    response_model=ReviewSynthesis,
                )

            if raw_synthesis.usage is None:
                synthesis_usage = getattr(self.llm, "last_usage", None)
                if hasattr(self.llm, "get_last_usage"):
                    synthesis_usage = self.llm.get_last_usage() or synthesis_usage
                raw_synthesis.usage = synthesis_usage

            return self._post_process(raw_synthesis, source_findings, alias_map)
        except Exception as exc:
            log_event(
                _logger,
                logging.WARNING,
                "synthesis_fallback",
                f"LLM synthesis failed ({exc}); falling back to deterministic synthesis",
                data={
                    "reason": str(exc) or exc.__class__.__name__,
                    "error_type": exc.__class__.__name__,
                    "source_findings_count": len(source_findings),
                },
                exc_info=True,
            )
            warn_msg = (
                f"⚠ [synthesis] Synthesis LLM failed ({exc}); "
                "falling back to deterministic synthesis to preserve all findings."
            )
            try:
                from erboard.progress import CLIProgressReporter

                active = CLIProgressReporter.get_active()
                if active is not None and getattr(active, "_status", None) is not None:
                    active.update_status(
                        "⚠ LLM synthesis failed; falling back to deterministic synthesis..."
                    )
            except Exception:
                pass

            if getattr(self.llm, "debug", False):
                sink = getattr(self.llm, "debug_sink", None)
                if sink is not None:
                    sink(warn_msg)
                else:
                    sys.stderr.write(f"{warn_msg}\n")
                    sys.stderr.flush()
            else:
                sys.stderr.write(f"{warn_msg}\n")
                sys.stderr.flush()

            fallback = synthesize_deterministically(source_findings)
            synthesis_usage = getattr(self.llm, "last_usage", None)
            if hasattr(self.llm, "get_last_usage"):
                synthesis_usage = self.llm.get_last_usage() or synthesis_usage
            fallback.usage = synthesis_usage
            fallback.used_deterministic_fallback = True
            fallback.fallback_reason = str(exc) or exc.__class__.__name__
            return fallback

    def _normalize_findings(
        self,
        findings: Sequence[SourceFinding] | Sequence[Finding] | Sequence[AgentResult] | Any,
    ) -> list[SourceFinding]:
        """Convert varied input formats into a uniform list of SourceFinding instances."""
        if hasattr(findings, "collect_source_findings"):
            return findings.collect_source_findings()

        normalized: list[SourceFinding] = []

        for idx, item in enumerate(findings):
            if isinstance(item, SourceFinding):
                normalized.append(item)
            elif isinstance(item, AgentResult):
                agent_name = item.agent_name or f"specialist-{idx + 1}"
                for f_idx, finding in enumerate(item.findings):
                    normalized.append(
                        SourceFinding.from_finding(
                            finding,
                            agent_name=agent_name,
                            index=f_idx,
                        ),
                    )
            elif isinstance(item, Finding):
                agent_name = (
                    item.category.value if hasattr(item.category, "value") else str(item.category)
                )
                normalized.append(
                    SourceFinding.from_finding(
                        item,
                        agent_name=agent_name,
                        index=idx,
                    ),
                )

        return normalized

    def _post_process(
        self,
        synthesis: ReviewSynthesis,
        source_findings: list[SourceFinding],
        alias_map: dict[str, list[str]],
    ) -> ReviewSynthesis:
        """Enforce strict preservation invariants on LLM-generated synthesis."""
        source_map: dict[str, SourceFinding] = {sf.id: sf for sf in source_findings}

        clean_findings: list[SynthesizedFinding] = []
        referenced_source_ids: set[str] = set()
        emitted_alias_groups: set[tuple[str, ...]] = set()

        for finding in synthesis.findings:
            expanded_ids: set[str] = set()

            for fid in finding.finding_ids:
                if fid in alias_map:
                    expanded_ids.update(alias_map[fid])
                elif fid in source_map:
                    expanded_ids.add(fid)

            if not expanded_ids:
                continue

            sorted_ids = sorted(expanded_ids)
            alias_group = tuple(sorted_ids)

            # The LLM may accidentally emit the same deterministic duplicate
            # group more than once. Keep only the first synthesized finding.
            if alias_group in emitted_alias_groups:
                continue

            emitted_alias_groups.add(alias_group)
            referenced_source_ids.update(sorted_ids)

            allowed_evidence: set[str] = {
                ev_id
                for fid in sorted_ids
                if fid in source_map
                for ev_id in source_map[fid].evidence_ids
            }

            valid_evidence = sorted({ev for ev in finding.evidence_ids if ev in allowed_evidence})

            if not valid_evidence:
                valid_evidence = sorted(allowed_evidence)

            source_categories = {
                source_map[fid].category for fid in sorted_ids if fid in source_map
            }

            category = finding.category

            if category not in source_categories:
                category = source_map[sorted_ids[0]].category

            source_severities = [
                source_map[fid].severity for fid in sorted_ids if fid in source_map
            ]

            highest_severity = max(
                source_severities,
                key=lambda severity: SEVERITY_ORDER.get(severity, 0),
            )

            source_confidences = [
                source_map[fid].confidence for fid in sorted_ids if fid in source_map
            ]
            max_confidence = max(source_confidences) if source_confidences else 1.0

            # Synthesized confidence must not exceed the strongest supported source confidence
            conf_val = getattr(finding, "confidence", None)
            if conf_val is not None:
                confidence = min(conf_val, max_confidence)
            else:
                confidence = max_confidence
            confidence = max(0.0, min(1.0, float(confidence)))

            source_cits = [
                c
                for fid in sorted_ids
                if fid in source_map
                for c in getattr(source_map[fid], "evidence_citations", [])
                if c.evidence_id in allowed_evidence
            ]
            finding_cits = [
                c
                for c in getattr(finding, "evidence_citations", [])
                if c.evidence_id in allowed_evidence
            ]
            merged_citations = merge_evidence_citations(finding_cits or source_cits)

            clean_findings.append(
                SynthesizedFinding(
                    finding_ids=sorted_ids,
                    title=finding.title,
                    summary=finding.summary,
                    impact=finding.impact,
                    recommendation=finding.recommendation,
                    category=category,
                    severity=highest_severity,
                    confidence=confidence,
                    evidence_ids=valid_evidence,
                    evidence_citations=merged_citations,
                ),
            )

        # Invariant: Never silently drop any source finding
        missing_ids = set(source_map.keys()) - referenced_source_ids
        for sf_id in sorted(missing_ids):
            sf = source_map[sf_id]
            clean_findings.append(
                SynthesizedFinding(
                    finding_ids=[sf.id],
                    title=sf.title,
                    summary=sf.description,
                    impact=sf.impact,
                    recommendation=sf.recommendation,
                    category=sf.category,
                    severity=sf.severity,
                    confidence=sf.confidence,
                    evidence_ids=list(sf.evidence_ids),
                    evidence_citations=list(getattr(sf, "evidence_citations", []) or []),
                ),
            )

        # Invariant: Themes must only reference existing source finding IDs
        valid_themes = []
        for theme in synthesis.themes:
            clean_fids = [fid for fid in theme.finding_ids if fid in source_map]
            if clean_fids:
                valid_themes.append(
                    theme.model_copy(
                        update={"finding_ids": clean_fids},
                    ),
                )

        exec_summary = synthesis.executive_summary
        if not exec_summary:
            exec_summary = (
                f"Consolidated {len(source_findings)} specialist findings into "
                f"{len(clean_findings)} findings across {len(valid_themes)} themes."
            )

        return ReviewSynthesis(
            findings=clean_findings,
            themes=valid_themes,
            executive_summary=exec_summary,
            usage=synthesis.usage,
        )

    @staticmethod
    def _build_prompt(findings: Sequence[SourceFinding]) -> str:
        """Construct the synthesis user prompt with specialist findings."""
        lines: list[str] = [
            "Here are the specialist findings to consolidate:",
            "",
        ]

        for finding in findings:
            evidence_str = ", ".join(finding.evidence_ids) if finding.evidence_ids else "none"
            lines.extend(
                [
                    f"Finding ID: {finding.id}",
                    f"Agent: {finding.agent_name}",
                    f"Category: {finding.category.value}",
                    f"Severity: {finding.severity.value}",
                    f"Confidence: {finding.confidence:.2f}",
                    f"Title: {finding.title.strip()}",
                    f"Summary: {finding.description.strip()}",
                    f"Impact: {finding.impact.strip()}",
                    f"Recommendation: {finding.recommendation.strip()}",
                    f"Evidence IDs: {evidence_str}",
                    "---",
                ],
            )

        return "\n".join(lines)
