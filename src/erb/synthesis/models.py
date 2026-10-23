from __future__ import annotations

from pydantic import BaseModel, Field
from pydantic.json_schema import SkipJsonSchema

from erb.core.findings import (
    Finding,
    FindingCategory,
    FindingPriority,
    FindingSeverity,
    derive_priority,
)
from erb.evidence.models import ResolvedEvidence
from erb.llm.models import LLMUsage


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
    evidence: list[str] = Field(default_factory=list)
    evidence_details: list[ResolvedEvidence] = Field(default_factory=list)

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
    evidence: list[str] = Field(default_factory=list)
    evidence_details: list[ResolvedEvidence] = Field(default_factory=list)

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
