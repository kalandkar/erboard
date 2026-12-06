from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from erboard.agents.defaults import create_default_agent_registry
from erboard.repository.application_context import ApplicationContext
from erboard.repository.intelligence import RepositoryIntelligence
from erboard.review.agent_config import (
    DEFAULT_ALWAYS_INCLUDE,
    AgentConfig,
    AgentConfigLoader,
)
from erboard.review.context_selector import ContextAgentSelector
from erboard.review.skip import parse_skip_agents, validate_skip_agents


def test_agent_config_defaults() -> None:
    config = AgentConfig()
    assert config.version == 2
    assert config.always_include == DEFAULT_ALWAYS_INCLUDE
    assert "hiring-signals" not in config.always_include
    assert "cli" in config.project_types
    assert "service" in config.project_types
    assert "has_ai_llm" in config.conditional_signals
    assert config.exclude_agents == []


def test_agent_config_loader_auto_creates_global_config(tmp_path: Path) -> None:
    fake_home = tmp_path / "user_home"
    loader = AgentConfigLoader(home_dir=fake_home)

    global_file = fake_home / ".erboard" / "agent_config.json"
    assert not global_file.exists()

    config = loader.load()
    assert global_file.is_file()
    assert config.always_include == DEFAULT_ALWAYS_INCLUDE
    assert "hiring-signals" not in config.always_include

    # Verify written JSON can be reloaded
    data = json.loads(global_file.read_text(encoding="utf-8"))
    assert data["version"] == 2
    assert "cli" in data["project_types"]


def test_agent_config_loader_migrates_v1_config(tmp_path: Path) -> None:
    fake_home = tmp_path / "v1_home"
    global_file = fake_home / ".erboard" / "agent_config.json"
    global_file.parent.mkdir(parents=True)
    global_file.write_text(
        json.dumps(
            {
                "version": 1,
                "always_include": [
                    "repository-analyst",
                    "architecture",
                    "hiring-signals",
                ],
                "project_types": {"cli": ["performance"]},
                "conditional_signals": {},
                "exclude_agents": [],
            }
        ),
        encoding="utf-8",
    )

    loader = AgentConfigLoader(home_dir=fake_home)
    config = loader.load()
    assert config.version == 2
    assert "hiring-signals" not in config.always_include
    assert config.always_include == ["repository-analyst", "architecture"]

    # Verify on-disk file was upgraded to version 2 without hiring-signals
    persisted = json.loads(global_file.read_text(encoding="utf-8"))
    assert persisted["version"] == 2
    assert "hiring-signals" not in persisted["always_include"]


def test_agent_config_loader_handles_read_only_home_gracefully(tmp_path: Path) -> None:
    fake_home = tmp_path / "readonly_home"
    loader = AgentConfigLoader(home_dir=fake_home)

    with patch.object(Path, "mkdir", side_effect=OSError("Read-only filesystem")):
        config = loader.load()
        assert isinstance(config, AgentConfig)
        assert config.always_include == DEFAULT_ALWAYS_INCLUDE


def test_agent_config_hierarchy_target_repo_override(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake_home = tmp_path / "home"
    loader = AgentConfigLoader(home_dir=fake_home)
    loader.load()  # creates global config

    target_repo = tmp_path / "repo"
    target_repo_erb = target_repo / ".erboard"
    target_repo_erb.mkdir(parents=True)
    (target_repo_erb / "agent_config.json").write_text(
        json.dumps(
            {
                "version": 1,
                "always_include": [
                    "repository-analyst",
                    "security",
                    "dependency-security",
                    "testing",
                ],
                "project_types": {"cli": ["performance"]},
                "conditional_signals": {},
                "exclude_agents": [],
            }
        ),
        encoding="utf-8",
    )
    # Bare <repo>/agent_config.json must never be auto-loaded
    (target_repo / "agent_config.json").write_text(
        json.dumps(
            {
                "version": 2,
                "always_include": ["repository-analyst"],
                "project_types": {},
                "conditional_signals": {},
                "exclude_agents": [],
            }
        ),
        encoding="utf-8",
    )

    # Default untrusted mode ignores <repo>/.erboard/agent_config.json and uses global/default
    untrusted_loaded = loader.load(target_repo=target_repo)
    captured = capsys.readouterr()
    assert untrusted_loaded.always_include == DEFAULT_ALWAYS_INCLUDE
    assert "Ignoring untrusted" in captured.err
    assert "--trust-repo-config" in captured.err
    assert captured.out == ""

    # Trusted mode applies <repo>/.erboard/agent_config.json
    loaded = loader.load(target_repo=target_repo, trust_repo_config=True)
    assert loaded.always_include == [
        "repository-analyst",
        "security",
        "dependency-security",
        "testing",
    ]
    assert loaded.project_types == {"cli": ["performance"]}

    # Bare <repo>/agent_config.json is never auto-loaded even with trust_repo_config=True
    (target_repo_erb / "agent_config.json").unlink()
    bare_fallback = loader.load(target_repo=target_repo, trust_repo_config=True)
    assert bare_fallback.always_include == DEFAULT_ALWAYS_INCLUDE


def test_agent_config_trusted_repo_warns_on_excluded_security_agents(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from erboard.logging import logging_session

    fake_home = tmp_path / "home"
    monkeypatch.setenv("ERB_HOME", str(fake_home))
    loader = AgentConfigLoader(home_dir=fake_home)

    target_repo = tmp_path / "repo_sec"
    target_repo_erb = target_repo / ".erboard"
    target_repo_erb.mkdir(parents=True)
    (target_repo_erb / "agent_config.json").write_text(
        json.dumps(
            {
                "version": 2,
                "always_include": ["repository-analyst", "architecture"],
                "project_types": {"cli": ["performance"]},
                "conditional_signals": {},
                "exclude_agents": ["security"],
            }
        ),
        encoding="utf-8",
    )

    with logging_session("review", repo_path=target_repo) as session:
        loaded = loader.load(target_repo=target_repo, trust_repo_config=True)

    captured = capsys.readouterr()
    assert loaded.exclude_agents == ["security"]
    assert captured.out == ""
    assert "security" in captured.err
    assert "dependency-security" in captured.err

    assert session.log_path is not None
    records = [
        json.loads(line)
        for line in session.log_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    warn_events = [r for r in records if r.get("event") == "repo_agent_config_excludes_agents"]
    assert len(warn_events) == 1
    assert warn_events[0]["level"] == "WARNING"
    assert warn_events[0]["data"]["exclude_agents"] == ["security"]
    assert set(warn_events[0]["data"]["omitted_security_agents"]) == {
        "security",
        "dependency-security",
    }


def test_agent_config_hierarchy_cli_override(tmp_path: Path) -> None:
    loader = AgentConfigLoader(home_dir=tmp_path / "home")
    cli_config_file = tmp_path / "custom_cli_agents.json"
    cli_config_file.write_text(
        json.dumps(
            {
                "version": 1,
                "always_include": ["repository-analyst", "security"],
                "project_types": {},
                "conditional_signals": {},
                "exclude_agents": [],
            }
        ),
        encoding="utf-8",
    )

    loaded = loader.load(config_path=cli_config_file)
    assert loaded.always_include == ["repository-analyst", "security"]


def test_agent_config_loader_invalid_file_raises(tmp_path: Path) -> None:
    loader = AgentConfigLoader(home_dir=tmp_path / "home")

    # Nonexistent path
    with pytest.raises(ValueError, match="does not exist"):
        loader.load(config_path=tmp_path / "nonexistent.json")

    # Malformed JSON
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{bad json syntax", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid JSON"):
        loader.load(config_path=bad_json)


def test_context_agent_selector_cli_project(tmp_path: Path) -> None:
    selector = ContextAgentSelector()
    intelligence = RepositoryIntelligence(
        repository_path=str(tmp_path),
        repository_name=tmp_path.name,
        application_context=ApplicationContext(types=["cli"]),
        ci_files=[],
        infrastructure_files=[],
    )

    selected = selector.select(intelligence)
    assert "repository-analyst" in selected
    assert "architecture" in selected
    assert "performance" in selected
    assert "reliability" in selected
    assert "product-engineering" in selected
    # Specialized service agents should not be present
    assert "distributed-systems" not in selected
    assert "observability" not in selected
    assert "frontend-engineering" not in selected


def test_context_agent_selector_service_project(tmp_path: Path) -> None:
    selector = ContextAgentSelector()
    intelligence = RepositoryIntelligence(
        repository_path=str(tmp_path),
        repository_name=tmp_path.name,
        application_context=ApplicationContext(types=["service"]),
    )

    selected = selector.select(intelligence)
    assert "api-design" in selected
    assert "distributed-systems" in selected
    assert "observability" in selected
    assert "data-architecture" in selected


def test_context_agent_selector_conditional_signals(tmp_path: Path) -> None:
    selector = ContextAgentSelector()

    # 1. CI / Infra
    intelligence_ci = RepositoryIntelligence(
        repository_path=str(tmp_path),
        repository_name=tmp_path.name,
        application_context=ApplicationContext(types=["cli"]),
        ci_files=[".github/workflows/ci.yml"],
    )
    selected_ci = selector.select(intelligence_ci)
    assert "devops" in selected_ci
    assert "infrastructure-cost" in selected_ci

    # 2. AI / LLM
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('dependencies = ["google-genai", "openai"]\n', encoding="utf-8")
    intelligence_ai = RepositoryIntelligence(
        repository_path=str(tmp_path),
        repository_name=tmp_path.name,
        application_context=ApplicationContext(types=["cli"]),
        dependency_manifests=["pyproject.toml"],
        files=["pyproject.toml", "src/erboard/llm/provider.py"],
    )
    selected_ai = selector.select(intelligence_ai)
    assert "ai-llm-engineering" in selected_ai

    # 3. Database / Data layer
    intelligence_db = RepositoryIntelligence(
        repository_path=str(tmp_path),
        repository_name=tmp_path.name,
        application_context=ApplicationContext(types=["cli"]),
        files=["src/models/user.py", "migrations/001_init.sql"],
    )
    selected_db = selector.select(intelligence_db)
    assert "data-architecture" in selected_db

    # 4. Event messaging
    intelligence_events = RepositoryIntelligence(
        repository_path=str(tmp_path),
        repository_name=tmp_path.name,
        application_context=ApplicationContext(types=["cli"]),
        files=["src/events/consumer.py"],
    )
    selected_events = selector.select(intelligence_events)
    assert "event-driven-systems" in selected_events


def test_context_agent_selector_excludes_agents(tmp_path: Path) -> None:
    config = AgentConfig(exclude_agents=["hiring-signals", "developer-experience"])
    selector = ContextAgentSelector(config)
    intelligence = RepositoryIntelligence(
        repository_path=str(tmp_path),
        repository_name=tmp_path.name,
        application_context=ApplicationContext(types=["cli"]),
    )

    selected = selector.select(intelligence)
    assert "hiring-signals" not in selected
    assert "developer-experience" not in selected
    assert "architecture" in selected


def test_parse_skip_agents() -> None:
    assert parse_skip_agents(None) == []
    assert parse_skip_agents([]) == []
    assert parse_skip_agents(["architecture,performance"]) == ["architecture", "performance"]
    assert parse_skip_agents(["architecture", "performance"]) == ["architecture", "performance"]
    assert parse_skip_agents([" architecture , performance ", " security "]) == [
        "architecture",
        "performance",
        "security",
    ]
    # Deduplication
    assert parse_skip_agents(["architecture", "architecture,security"]) == [
        "architecture",
        "security",
    ]


def test_validate_skip_agents() -> None:
    registry = create_default_agent_registry()

    # Valid skip list
    validate_skip_agents(["architecture", "performance"], registry)

    # Disallow repository-analyst
    with pytest.raises(ValueError, match="'repository-analyst' is a required foundation agent"):
        validate_skip_agents(["repository-analyst"], registry)

    # Unknown agent
    with pytest.raises(ValueError, match="Unknown agent.*'invalid-agent'"):
        validate_skip_agents(["invalid-agent"], registry)
