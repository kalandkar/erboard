from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field

DEFAULT_ALWAYS_INCLUDE: list[str] = [
    "repository-analyst",
    "architecture",
    "code-quality",
    "maintainability",
    "security",
    "dependency-security",
    "testing",
    "documentation",
    "developer-experience",
]

DEFAULT_PROJECT_TYPES: dict[str, list[str]] = {
    "cli": [
        "performance",
        "reliability",
        "product-engineering",
    ],
    "service": [
        "api-design",
        "performance",
        "scalability",
        "reliability",
        "distributed-systems",
        "data-architecture",
        "caching",
        "observability",
        "devops",
        "production-readiness",
        "infrastructure-cost",
        "product-engineering",
    ],
    "worker": [
        "performance",
        "scalability",
        "reliability",
        "distributed-systems",
        "event-driven-systems",
        "data-architecture",
        "caching",
        "observability",
        "devops",
        "production-readiness",
        "infrastructure-cost",
        "product-engineering",
    ],
    "frontend": [
        "frontend-engineering",
        "performance",
        "reliability",
        "caching",
        "product-engineering",
    ],
    "library": [
        "api-design",
        "performance",
        "reliability",
    ],
    "tooling": [
        "performance",
        "reliability",
    ],
    "unknown": [
        "performance",
        "reliability",
        "product-engineering",
    ],
}

DEFAULT_CONDITIONAL_SIGNALS: dict[str, list[str]] = {
    "has_ci_or_infra": [
        "devops",
        "infrastructure-cost",
    ],
    "has_ai_llm": [
        "ai-llm-engineering",
    ],
    "has_database_or_data_layer": [
        "data-architecture",
    ],
    "has_event_messaging": [
        "event-driven-systems",
    ],
}


class AgentConfig(BaseModel):
    version: int = 2
    always_include: list[str] = Field(default_factory=lambda: list(DEFAULT_ALWAYS_INCLUDE))
    project_types: dict[str, list[str]] = Field(
        default_factory=lambda: {k: list(v) for k, v in DEFAULT_PROJECT_TYPES.items()}
    )
    conditional_signals: dict[str, list[str]] = Field(
        default_factory=lambda: {k: list(v) for k, v in DEFAULT_CONDITIONAL_SIGNALS.items()}
    )
    exclude_agents: list[str] = Field(default_factory=list)


class AgentConfigLoader:
    """Loads agent configuration following the resolution hierarchy."""

    def __init__(self, home_dir: Path | None = None) -> None:
        self.home_dir = home_dir

    def get_global_path(self) -> Path:
        if self.home_dir is not None:
            return self.home_dir / ".erboard" / "agent_config.json"
        from erboard.llm.settings import get_erb_home

        return get_erb_home() / "agent_config.json"

    def ensure_global_config(self) -> Path | None:
        """Auto-create ~/.erboard/agent_config.json if missing.

        Gracefully handles read-only environments by returning None.
        """
        try:
            config_path = self.get_global_path()
            if not config_path.exists():
                config_path.parent.mkdir(parents=True, exist_ok=True)
                default_config = AgentConfig()
                config_path.write_text(
                    default_config.model_dump_json(indent=2) + "\n",
                    encoding="utf-8",
                )
            return config_path
        except OSError:
            return None

    def load(
        self,
        target_repo: Path | None = None,
        config_path: Path | None = None,
    ) -> AgentConfig:
        """Resolve and load AgentConfig based on the priority hierarchy.

        Hierarchy:
        1. Explicit CLI override (--agent-config <path>)
        2. Target repository config (<target-repo>/.erboard/agent_config.json or agent_config.json)
        3. User global config (~/.erboard/agent_config.json, created on first run if missing)
        4. Built-in defaults
        """
        # 1. Explicit CLI override
        if config_path is not None:
            resolved_path = Path(config_path).resolve()
            if not resolved_path.exists():
                raise ValueError(f"Agent configuration file does not exist: {resolved_path}")
            if not resolved_path.is_file():
                raise ValueError(f"Agent configuration path is not a file: {resolved_path}")
            return self._parse_file(resolved_path)

        # 2. Target repository config
        if target_repo is not None:
            repo_path = Path(target_repo).resolve()
            for candidate in (
                repo_path / ".erboard" / "agent_config.json",
                repo_path / "agent_config.json",
            ):
                if candidate.is_file():
                    return self._parse_file(candidate)

        # 3. User global config
        global_path = self.get_global_path()
        if global_path.is_file():
            return self._parse_file(global_path)

        created_path = self.ensure_global_config()
        if created_path is not None and created_path.is_file():
            return self._parse_file(created_path)

        # 4. Built-in Python defaults
        return AgentConfig()

    def _parse_file(self, path: Path) -> AgentConfig:
        try:
            content = path.read_text(encoding="utf-8")
            data = json.loads(content)
            version = data.get("version", 1)
            if version < 2:
                always_inc = data.get("always_include", [])
                if "hiring-signals" in always_inc:
                    data["always_include"] = [a for a in always_inc if a != "hiring-signals"]
                data["version"] = 2
                migrated = AgentConfig.model_validate(data)
                try:
                    path.write_text(
                        migrated.model_dump_json(indent=2) + "\n",
                        encoding="utf-8",
                    )
                except OSError:
                    pass
                return migrated
            return AgentConfig.model_validate(data)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON in agent configuration file '{path}': {exc}") from exc
        except Exception as exc:
            raise ValueError(f"Failed to load agent configuration file '{path}': {exc}") from exc
