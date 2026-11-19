from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from erboard.core.agent_group import AgentGroup
from erboard.core.findings import Finding, FindingCategory
from erboard.evidence.policy import EvidencePolicy
from erboard.llm.models import LLMUsage

if TYPE_CHECKING:
    from erboard.review.state import ReviewState
else:
    ReviewState = object


class AgentResult(BaseModel):
    agent_name: str = ""
    summary: str

    score: float | None = Field(
        default=None,
        ge=0.0,
        le=5.0,
    )

    strengths: list[str] = Field(
        default_factory=list,
    )

    findings: list[Finding] = Field(
        default_factory=list,
    )

    limitations: list[str] = Field(
        default_factory=list,
    )

    data: SkipJsonSchema[dict[str, object]] = Field(
        default_factory=dict,
    )

    usage: SkipJsonSchema[LLMUsage | None] = Field(
        default=None,
    )

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        d = dict(data)
        if "summary" not in d or d["summary"] is None or d["summary"] == "":
            for alias in (
                "overview",
                "repository_summary",
                "executive_summary",
                "analysis",
                "description",
                "evaluation",
            ):
                if d.get(alias):
                    d["summary"] = str(d[alias])
                    break
            else:
                agent = d.get("agent_name") or "Agent"
                d["summary"] = f"{agent} review evaluation completed."

        for field in ("strengths", "limitations"):
            val = d.get(field)
            if val is None:
                d[field] = []
            elif isinstance(val, str):
                d[field] = [val]
            elif not isinstance(val, list):
                d[field] = [val]

        if "findings" not in d or d["findings"] is None:
            d["findings"] = []
        elif not isinstance(d["findings"], list):
            d["findings"] = [d["findings"]]

        return d


class AgentContext(BaseModel):
    repository_path: str
    repository_name: str

    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)

    files: list[str] = Field(default_factory=list)

    metadata: dict[str, object] = Field(default_factory=dict)

    review_state: "ReviewState | None" = None
    llm: Any = None


class Agent(ABC):
    """Base contract for every engineering review agent."""

    name: str
    description: str

    @property
    def evidence_policy(self) -> EvidencePolicy:
        """Return the repository evidence required by this agent."""
        return EvidencePolicy()

    @property
    def dependencies(self) -> tuple[str, ...]:
        """Return agent names that must complete before this agent runs."""
        return ()

    @property
    def group(self) -> AgentGroup:
        """Return the engineering domain reviewed by this agent."""
        return AgentGroup.QUALITY

    @property
    def tags(self) -> frozenset[str]:
        """Return metadata tags used for agent selection."""
        return frozenset()

    @property
    def allowed_finding_categories(self) -> frozenset[FindingCategory]:
        """Return finding categories this agent is allowed to produce."""
        return frozenset(FindingCategory)

    @abstractmethod
    def should_run(
        self,
        context: AgentContext,
    ) -> bool:
        """Determine whether this agent applies to the repository."""
        raise NotImplementedError

    @abstractmethod
    def run(
        self,
        context: AgentContext,
    ) -> AgentResult:
        """Execute the review."""
        raise NotImplementedError


AgentContext.model_rebuild()
