from pydantic import BaseModel, Field

from erb.core.agent import AgentResult


class ReviewContext(BaseModel):
    """Prepared repository context supplied to an engineering agent."""

    repository_name: str
    repository_path: str

    instructions: str
    evidence: str

    prior_results: dict[str, AgentResult] = Field(
        default_factory=dict,
    )
