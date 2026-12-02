from pydantic import BaseModel, Field

from erboard.repository.application_context import ApplicationContext


class FileStatistics(BaseModel):
    total_files: int = 0
    total_lines: int = 0
    files_by_extension: dict[str, int] = Field(default_factory=dict)


class RepositoryIntelligence(BaseModel):
    repository_path: str
    repository_name: str

    files: list[str] = Field(default_factory=list)

    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)

    package_managers: list[str] = Field(default_factory=list)
    dependency_manifests: list[str] = Field(default_factory=list)

    infrastructure_files: list[str] = Field(default_factory=list)
    script_files: list[str] = Field(default_factory=list)
    ci_files: list[str] = Field(default_factory=list)
    documentation_files: list[str] = Field(default_factory=list)
    test_files: list[str] = Field(default_factory=list)
    external_docs_urls: list[str] = Field(default_factory=list)

    statistics: FileStatistics = Field(default_factory=FileStatistics)

    git: dict[str, object] = Field(default_factory=dict)

    characteristics: dict[str, bool] = Field(default_factory=dict)

    application_context: ApplicationContext = Field(default_factory=ApplicationContext)

    warnings: list[str] = Field(default_factory=list)
