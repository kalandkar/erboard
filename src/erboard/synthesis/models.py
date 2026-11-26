from __future__ import annotations

from typing import Self

from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic.json_schema import SkipJsonSchema

from erboard.core.findings import (
    Finding,
    FindingCategory,
    FindingPriority,
    FindingSeverity,
    derive_priority,
)
from erboard.evidence.models import ContributorAttribution, EvidenceCitation, ResolvedEvidence
from erboard.llm.models import LLMUsage


class SourceFinding(BaseModel):
    """A specialist finding tagged with deterministic source metadata."""

    id: str
    agent_name: str
    category: FindingCategory
    severity: FindingSeverity
    title: str
    description: str
    impact: str
    recommendation: str
    confidence: float = 1.0
    evidence_ids: list[str] = Field(default_factory=list)
    evidence_citations: list[EvidenceCitation] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)
    evidence_details: list[ResolvedEvidence] = Field(default_factory=list)
    contributors: list[ContributorAttribution] = Field(default_factory=list)
    primary_contributor: str | None = None

    @model_validator(mode="after")
    def _sync_evidence_citations(self) -> Self:
        current_ids = list(self.evidence_ids or [])
        citation_ids = [c.evidence_id for c in self.evidence_citations if c.evidence_id]

        combined_ids = list(current_ids)
        for cid in citation_ids:
            if cid not in combined_ids:
                combined_ids.append(cid)

        covered_ids = {c.evidence_id for c in self.evidence_citations}
        updated_citations = list(self.evidence_citations)
        for eid in combined_ids:
            if eid not in covered_ids:
                updated_citations.append(EvidenceCitation(evidence_id=eid))
                covered_ids.add(eid)

        object.__setattr__(self, "evidence_ids", combined_ids)
        object.__setattr__(self, "evidence_citations", updated_citations)
        return self

    @property
    def priority(self) -> FindingPriority:
        """Derived priority based on severity and confidence."""
        return derive_priority(self.severity, self.confidence)

    @classmethod
    def from_finding(
        cls,
        finding: Finding,
        *,
        agent_name: str,
        index: int,
    ) -> SourceFinding:
        """Create a deterministic source finding from an agent finding."""
        return cls(
            id=f"{agent_name}:{index + 1}",
            agent_name=agent_name,
            category=finding.category,
            severity=finding.severity,
            title=finding.title,
            description=finding.description,
            impact=finding.impact,
            recommendation=finding.recommendation,
            confidence=finding.confidence,
            evidence_ids=list(finding.evidence_ids),
            evidence_citations=list(getattr(finding, "evidence_citations", []) or []),
        )


class SynthesizedFinding(BaseModel):
    """A consolidated engineering finding referencing one or more source findings."""

    id: str | None = None
    finding_ids: list[str] = Field(default_factory=list)
    title: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    impact: str = ""
    recommendation: str = ""
    category: FindingCategory = FindingCategory.GENERAL
    severity: FindingSeverity = FindingSeverity.MEDIUM
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    evidence_ids: list[str] = Field(default_factory=list)
    evidence_citations: list[EvidenceCitation] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)
    evidence_details: list[ResolvedEvidence] = Field(default_factory=list)
    contributors: list[ContributorAttribution] = Field(default_factory=list)
    primary_contributor: str | None = None
    source_agents: list[str] = Field(default_factory=list)
    corroboration_count: int = 1
    matched_themes: list[str] = Field(default_factory=list)
    triage_status: str = "open"
    models: SkipJsonSchema[list[str]] = Field(default_factory=list)
    providers: SkipJsonSchema[list[str]] = Field(default_factory=list)

    @field_validator("triage_status")
    @classmethod
    def _validate_triage_status(cls, v: str) -> str:
        val = (v or "open").lower().strip()
        allowed = {"open", "in_progress", "acknowledged", "false_positive"}
        if val not in allowed:
            return "open"
        return val

    @model_validator(mode="after")
    def _sync_evidence_citations(self) -> Self:
        current_ids = list(self.evidence_ids or [])
        citation_ids = [c.evidence_id for c in self.evidence_citations if c.evidence_id]

        combined_ids = list(current_ids)
        for cid in citation_ids:
            if cid not in combined_ids:
                combined_ids.append(cid)

        covered_ids = {c.evidence_id for c in self.evidence_citations}
        updated_citations = list(self.evidence_citations)
        for eid in combined_ids:
            if eid not in covered_ids:
                updated_citations.append(EvidenceCitation(evidence_id=eid))
                covered_ids.add(eid)

        object.__setattr__(self, "evidence_ids", combined_ids)
        object.__setattr__(self, "evidence_citations", updated_citations)
        return self

    @model_validator(mode="after")
    def _compute_consensus(self) -> Self:
        if not self.source_agents and self.finding_ids:
            agents: set[str] = set()
            for fid in self.finding_ids:
                agent = fid.split(":")[0] if ":" in fid else fid
                if agent:
                    agents.add(agent)
            if agents:
                object.__setattr__(self, "source_agents", sorted(agents))
        if self.source_agents:
            if self.corroboration_count == 1 and len(self.source_agents) > 1:
                object.__setattr__(self, "corroboration_count", len(self.source_agents))
            elif self.corroboration_count < 1:
                object.__setattr__(self, "corroboration_count", max(1, len(self.source_agents)))
        elif self.corroboration_count < 1:
            object.__setattr__(self, "corroboration_count", 1)
        return self

    @property
    def description(self) -> str:
        return self.summary

    @property
    def priority(self) -> FindingPriority:
        """Derived priority based on severity and confidence."""
        return derive_priority(self.severity, self.confidence)


class ReviewTheme(BaseModel):
    """A cross-cutting engineering theme supported by multiple findings."""

    title: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    finding_ids: list[str] = Field(default_factory=list)


class ReviewSynthesis(BaseModel):
    """Consolidated review output produced by the synthesis agent."""

    findings: list[SynthesizedFinding] = Field(default_factory=list)
    themes: list[ReviewTheme] = Field(default_factory=list)
    executive_summary: str = ""
    usage: SkipJsonSchema[LLMUsage | None] = Field(default=None)
    used_deterministic_fallback: SkipJsonSchema[bool] = Field(default=False)
    fallback_reason: SkipJsonSchema[str | None] = Field(default=None)
