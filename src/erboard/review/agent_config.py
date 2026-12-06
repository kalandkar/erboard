from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

_SECURITY_AGENTS: tuple[str, ...] = ("security", "dependency-security")


def _emit_agent_config_log(
    level: int,
    event: str,
    msg: str,
    *,
    data: dict[str, Any] | None = None,
) -> None:
    """Emit a structured diagnostic log event when ERBoard logging is active."""
    try:
        if not logging.getLogger("erboard").handlers:
            return
        from erboard.logging import get_logger, log_event

        log_event(get_logger(__name__), level, event, msg, data=data)
    except Exception:
        pass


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
        self.last_loaded_source: Path | None = None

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
        *,
        trust_repo_config: bool = False,
    ) -> AgentConfig:
        """Resolve and load AgentConfig based on the priority hierarchy.

        Hierarchy:
        1. Explicit CLI override (--agent-config <path>)
        2. Target repository config (<target-repo>/.erboard/agent_config.json only,
           loaded ONLY when `trust_repo_config=True`)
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
            self.last_loaded_source = resolved_path
            return self._parse_file(resolved_path)

        # 2. Target repository config (<target-repo>/.erboard/agent_config.json only)
        if target_repo is not None:
            repo_path = Path(target_repo).resolve()
            repo_candidate = repo_path / ".erboard" / "agent_config.json"
            if repo_candidate.is_file():
                if not trust_repo_config:
                    sys.stderr.write(
                        f"Note: Ignoring untrusted {repo_candidate} "
                        "(pass --trust-repo-config to apply it).\n"
                    )
                    sys.stderr.flush()
                    _emit_agent_config_log(
                        logging.INFO,
                        "repo_agent_config_ignored",
                        f"Ignoring untrusted repository agent config: {repo_candidate}",
                        data={"source": str(repo_candidate)},
                    )
                else:
                    cfg = self._parse_file(repo_candidate)
                    self.last_loaded_source = repo_candidate
                    excluded_list = list(cfg.exclude_agents)
                    omitted_security = [
                        agent
                        for agent in _SECURITY_AGENTS
                        if agent not in cfg.always_include or agent in cfg.exclude_agents
                    ]
                    affected_agents = list(dict.fromkeys([*excluded_list, *omitted_security]))
                    if affected_agents:
                        affected_str = ", ".join(affected_agents)
                        sys.stderr.write(
                            f"Warning: Trusted repository config {repo_candidate} "
                            f"excludes/omits agent(s): {affected_str}\n"
                        )
                        sys.stderr.flush()
                        _emit_agent_config_log(
                            logging.WARNING,
                            "repo_agent_config_excludes_agents",
                            f"Trusted repository config excludes/omits agent(s): {affected_str}",
                            data={
                                "source": str(repo_candidate),
                                "exclude_agents": excluded_list,
                                "omitted_security_agents": omitted_security,
                            },
                        )
                    return cfg

        # 3. User global config
        global_path = self.get_global_path()
        if global_path.is_file():
            self.last_loaded_source = global_path
            return self._parse_file(global_path)

        created_path = self.ensure_global_config()
        if created_path is not None and created_path.is_file():
            self.last_loaded_source = created_path
            return self._parse_file(created_path)

        # 4. Built-in Python defaults
        self.last_loaded_source = None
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
