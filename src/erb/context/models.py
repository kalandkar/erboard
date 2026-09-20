from pydantic import BaseModel


class ReviewContext(BaseModel):
    """Prepared repository context supplied to an engineering agent."""

    repository_name: str
    repository_path: str

    instructions: str
    evidence: str
