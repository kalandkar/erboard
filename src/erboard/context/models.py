from pydantic import BaseModel, Field

from erboard.core.agent import AgentResult
from erboard.evidence.models import EvidenceItem


class ReviewContext(BaseModel):
    """Prepared repository context supplied to an engineering agent."""

    repository_name: str
    repository_path: str

    instructions: str
    evidence: str
    evidence_items: list[EvidenceItem] = Field(
        default_factory=list,
    )

    prior_results: dict[str, AgentResult] = Field(
        default_factory=dict,
    )

    repository_manifest: str = ""
    external_docs_urls: list[str] = Field(
        default_factory=list,
    )
    total_repository_files: int = 0
