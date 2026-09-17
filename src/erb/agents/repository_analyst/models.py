from pydantic import BaseModel, Field


class Component(BaseModel):
    name: str
    responsibility: str
    evidence: list[str] = Field(
        default_factory=list,
    )


class Interaction(BaseModel):
    source: str
    target: str
    mechanism: str
    evidence: list[str] = Field(
        default_factory=list,
    )


class ArchitecturalPattern(BaseModel):
    name: str
    description: str
    evidence: list[str] = Field(
        default_factory=list,
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
    )


class RepositoryAnalystResult(BaseModel):
    summary: str

    primary_language: str | None = None

    languages: list[str] = Field(
        default_factory=list,
    )

    frameworks: list[str] = Field(
        default_factory=list,
    )

    package_managers: list[str] = Field(
        default_factory=list,
    )

    components: list[Component] = Field(
        default_factory=list,
    )

    interactions: list[Interaction] = Field(
        default_factory=list,
    )

    architectural_patterns: list[ArchitecturalPattern] = Field(
        default_factory=list,
    )

    strengths: list[str] = Field(
        default_factory=list,
    )

    risks_to_investigate: list[str] = Field(
        default_factory=list,
    )

    unknowns: list[str] = Field(
        default_factory=list,
    )

    confidence: float = Field(
        ge=0.0,
        le=1.0,
    )
