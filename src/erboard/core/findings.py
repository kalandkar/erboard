from enum import StrEnum
from typing import Any, Self

from pydantic import BaseModel, Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from erboard.evidence.models import EvidenceCitation


class FindingSeverity(StrEnum):
    """Severity assigned to an engineering finding."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"

    @classmethod
    def _missing_(cls, value: object):
        if isinstance(value, str):
            val_lower = value.strip().lower()
            for member in cls:
                if member.value == val_lower or member.name.lower() == val_lower:
                    return member
        return super()._missing_(value)


class FindingCategory(StrEnum):
    """Engineering dimension associated with a finding."""

    ARCHITECTURE = "architecture"
    SECURITY = "security"
    PERFORMANCE = "performance"
    RELIABILITY = "reliability"
    SCALABILITY = "scalability"
    MAINTAINABILITY = "maintainability"
    TESTING = "testing"
    DOCUMENTATION = "documentation"
    OBSERVABILITY = "observability"
    DEVOPS = "devops"
    PRODUCTION_READINESS = "production_readiness"
    INFRASTRUCTURE_COST = "infrastructure_cost"
    DEVELOPER_EXPERIENCE = "developer_experience"
    PRODUCT_ENGINEERING = "product_engineering"
    FRONTEND_ENGINEERING = "frontend_engineering"
    AI_LLM_ENGINEERING = "ai_llm_engineering"
    HIRING_SIGNALS = "hiring_signals"
    CI_CD = "ci-cd"
    DEPENDENCIES = "dependencies"
    DEPENDENCY_SECURITY = "dependency-security"
    DATA = "data"
    DATA_ARCHITECTURE = "data-architecture"
    CACHING = "caching"
    API = "api"
    CODE_QUALITY = "code-quality"
    DISTRIBUTED_SYSTEMS = "distributed-systems"
    EVENT_DRIVEN_SYSTEMS = "event-driven-systems"
    OPERATIONS = "operations"
    GENERAL = "general"

    @classmethod
    def _missing_(cls, value: object):
        if value == "production-readiness":
            return cls.PRODUCTION_READINESS
        if value == "infrastructure-cost":
            return cls.INFRASTRUCTURE_COST
        if value == "developer-experience":
            return cls.DEVELOPER_EXPERIENCE
        if value == "product-engineering":
            return cls.PRODUCT_ENGINEERING
        if value == "frontend-engineering":
            return cls.FRONTEND_ENGINEERING
        if value == "ai-llm-engineering":
            return cls.AI_LLM_ENGINEERING
        if value in ("hiring-signals", "hiring_signals"):
            return cls.HIRING_SIGNALS
        if value == "distributed_systems":
            return cls.DISTRIBUTED_SYSTEMS
        if value == "event_driven_systems":
            return cls.EVENT_DRIVEN_SYSTEMS
        return super()._missing_(value)


class FindingPriority(StrEnum):
    """Urgency assigned to a finding, derived from severity and confidence."""

    P0 = "p0"
    P1 = "p1"
    P2 = "p2"
    P3 = "p3"

    @classmethod
    def _missing_(cls, value: object):
        if isinstance(value, str):
            val_lower = value.strip().lower()
            for member in cls:
                if member.value == val_lower or member.name.lower() == val_lower:
                    return member
        return super()._missing_(value)


def derive_priority(
    severity: FindingSeverity | str,
    confidence: float,
) -> FindingPriority:
    """Derive finding priority from severity and confidence deterministically.

    Severity represents engineering impact; confidence represents evidence strength.
    A critical issue with weak confidence should not automatically become top priority (P0).
    Likewise, an actionable medium issue with high confidence can be prioritized appropriately.
    """
    if isinstance(severity, str) and not isinstance(severity, FindingSeverity):
        try:
            severity = FindingSeverity(severity.lower())
        except ValueError:
            severity = FindingSeverity.MEDIUM

    conf = max(0.0, min(1.0, float(confidence)))

    if severity == FindingSeverity.CRITICAL:
        if conf >= 0.8:
            return FindingPriority.P0
        if conf >= 0.5:
            return FindingPriority.P1
        return FindingPriority.P2

    if severity == FindingSeverity.HIGH:
        if conf >= 0.8:
            return FindingPriority.P1
        if conf >= 0.5:
            return FindingPriority.P2
        return FindingPriority.P3

    if severity == FindingSeverity.MEDIUM:
        if conf >= 0.8:
            return FindingPriority.P2
        return FindingPriority.P3

    # LOW or INFO
    return FindingPriority.P3


class Finding(BaseModel):
    """A single evidence-backed engineering finding."""

    category: FindingCategory
    severity: FindingSeverity

    title: str = Field(min_length=1)
    description: str = Field(min_length=1)

    impact: str = Field(min_length=1)
    recommendation: str = Field(min_length=1)

    confidence: float = Field(
        ge=0.0,
        le=1.0,
    )

    evidence_ids: list[str] = Field(
        min_length=1,
    )
    evidence_citations: list[EvidenceCitation] = Field(
        default_factory=list,
    )
    providers: SkipJsonSchema[list[str]] = Field(
        default_factory=list,
    )
    models: SkipJsonSchema[list[str]] = Field(
        default_factory=list,
    )

    @model_validator(mode="before")
    @classmethod
    def _normalize_finding(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        d = dict(data)

        # 1. Severity: case-insensitive coercion
        if "severity" in d and d["severity"] is not None:
            if isinstance(d["severity"], str):
                sev_lower = d["severity"].strip().lower()
                for member in FindingSeverity:
                    if member.value == sev_lower or member.name.lower() == sev_lower:
                        d["severity"] = member
                        break
        elif "severity" not in d or d["severity"] is None:
            d["severity"] = FindingSeverity.MEDIUM

        # 2. Confidence: coerce percentage (e.g. 85 or "85%" -> 0.85)
        if "confidence" in d and d["confidence"] is not None:
            conf = d["confidence"]
            if isinstance(conf, str):
                c_clean = conf.strip()
                if c_clean.endswith("%"):
                    try:
                        d["confidence"] = max(0.0, min(1.0, float(c_clean[:-1].strip()) / 100.0))
                    except ValueError:
                        pass
                else:
                    try:
                        num = float(c_clean)
                        if num > 5.0 or (num > 1.0 and num.is_integer()):
                            d["confidence"] = max(0.0, min(1.0, num / 100.0))
                        else:
                            d["confidence"] = num
                    except ValueError:
                        pass
            elif isinstance(conf, int) and conf > 1:
                d["confidence"] = max(0.0, min(1.0, float(conf) / 100.0))
            elif isinstance(conf, float) and conf > 5.0:
                d["confidence"] = max(0.0, min(1.0, conf / 100.0))
        elif "confidence" not in d or d["confidence"] is None:
            d["confidence"] = 0.85

        # 3. Description and title defaults / aliases
        if ("description" not in d or not d["description"]) and d.get("summary"):
            d["description"] = str(d["summary"])
        if "title" not in d or not d["title"]:
            if d.get("summary"):
                d["title"] = str(d["summary"])[:100]
            elif d.get("description"):
                d["title"] = str(d["description"])[:100]

        # 4. Impact and recommendation defaults if missing
        if "impact" not in d or not d["impact"]:
            title = d.get("title") or "this finding"
            d["impact"] = f"Impact associated with {title}."
        if "recommendation" not in d or not d["recommendation"]:
            title = d.get("title") or "the identified issue"
            d["recommendation"] = f"Review and remediate {title}."

        # 5. Evidence IDs aliases / normalization
        if "evidence_ids" in d and d["evidence_ids"] is not None:
            if isinstance(d["evidence_ids"], str):
                d["evidence_ids"] = [d["evidence_ids"]]
        elif "evidence_id" in d and d["evidence_id"] is not None:
            eid = d["evidence_id"]
            d["evidence_ids"] = [eid] if isinstance(eid, str) else list(eid)
        elif "evidence" in d and d["evidence"] is not None:
            ev = d["evidence"]
            d["evidence_ids"] = [ev] if isinstance(ev, str) else list(ev)
        elif "evidence_citations" in d and d["evidence_citations"]:
            c_list = d["evidence_citations"]
            extracted = []
            for c in c_list:
                if isinstance(c, dict) and c.get("evidence_id"):
                    extracted.append(c["evidence_id"])
                elif hasattr(c, "evidence_id") and c.evidence_id:
                    extracted.append(c.evidence_id)
            if extracted:
                d["evidence_ids"] = extracted

        return d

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
