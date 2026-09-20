from pydantic import BaseModel, Field

from erb.evidence.source_roles import SourceRole


class EvidencePolicy(BaseModel):
    """Controls what repository evidence an agent should receive."""

    source_roles: list[SourceRole] = Field(
        default_factory=lambda: [
            SourceRole.ENTRYPOINT,
            SourceRole.API,
            SourceRole.SERVICE,
            SourceRole.DATA,
            SourceRole.WORKER,
            SourceRole.GENERIC,
        ]
    )

    include_dependencies: bool = True
    include_infrastructure: bool = True
    include_ci: bool = True
    include_documentation: bool = True
    include_tests: bool = True
    include_configuration: bool = True

    max_files: int = 40
    max_file_size: int = 100_000

    max_source_lines: int = 120
    source_context_lines: int = 8
