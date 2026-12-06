from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from erboard.core.findings import FindingCategory, FindingSeverity
from erboard.llm.config import LLMProviderName
from erboard.llm.errors import LLMConfigurationError
from erboard.llm.provider import LLMProvider
from erboard.policy.evaluator import ReviewPolicyEvaluator
from erboard.policy.models import FailureThreshold, ReviewPolicy
from erboard.reporting.formatter import ReportFormatter
from erboard.reporting.models import FinalReviewReport, OutputFormat, ReviewStatistics
from erboard.review.config import ReviewConfig, resolve_review_config
from erboard.review.profiles import ReviewProfile
from erboard.review.runner import ReviewRunner
from erboard.synthesis.models import SynthesizedFinding


def test_default_review_config(tmp_path: Path) -> None:
    config = ReviewConfig(repository=tmp_path)

    assert config.repository == tmp_path.resolve()
    assert config.provider == LLMProviderName.GEMINI
    assert config.model is None
    assert config.profiles == [ReviewProfile.AUTO]
    assert config.output_format == OutputFormat.TERMINAL
    assert config.fail_on == FailureThreshold.NONE
    assert config.output is None
    assert config.progress is True
    assert config.profile_names == ["auto"]
    assert config.profile_str == "auto"
    assert config.skip == []
    assert config.agent_config is None
    assert config.trust_repo_env is False
    assert config.trust_repo_config is False


def test_review_config_profile_full_explicit(tmp_path: Path) -> None:
    config = ReviewConfig(repository=tmp_path, profiles=[ReviewProfile.FULL])

    assert config.profiles == [ReviewProfile.FULL]
    assert config.profile_names == ["full"]
    assert config.profile_str == "full"


def test_review_config_skip_and_agent_config(tmp_path: Path) -> None:
    custom_cfg = tmp_path / "custom.json"
    custom_cfg.write_text("{}", encoding="utf-8")
    config = ReviewConfig(
        repository=tmp_path,
        skip=["architecture,performance", "security"],
        agent_config=custom_cfg,
    )

    assert config.skip == ["architecture", "performance", "security"]
    assert config.agent_config == custom_cfg.resolve()


def test_explicit_review_config(tmp_path: Path) -> None:
    output_path = tmp_path / "report.json"
    config = ReviewConfig(
        repository=tmp_path,
        provider=LLMProviderName.OPENROUTER,
        model="anthropic/claude-3.5-sonnet",
        profiles=[ReviewProfile.ARCHITECTURE, ReviewProfile.SECURITY],
        output_format=OutputFormat.JSON,
        fail_on=FailureThreshold.HIGH,
        output=output_path,
        progress=False,
    )

    assert config.repository == tmp_path.resolve()
    assert config.provider == LLMProviderName.OPENROUTER
    assert config.model == "anthropic/claude-3.5-sonnet"
    assert config.profiles == [ReviewProfile.ARCHITECTURE, ReviewProfile.SECURITY]
    assert config.output_format == OutputFormat.JSON
    assert config.fail_on == FailureThreshold.HIGH
    assert config.output == output_path
    assert config.progress is False
    assert config.profile_names == ["architecture", "security"]
    assert config.profile_str == "architecture,security"


def test_review_config_immutability(tmp_path: Path) -> None:
    config = ReviewConfig(repository=tmp_path)

    with pytest.raises((ValidationError, TypeError)):
        config.provider = LLMProviderName.OLLAMA  # type: ignore[misc]

    with pytest.raises((ValidationError, TypeError)):
        config.fail_on = FailureThreshold.HIGH  # type: ignore[misc]

    with pytest.raises((ValidationError, TypeError)):
        config.model = "override-model"  # type: ignore[misc]


def test_validation_invalid_repository_nonexistent(tmp_path: Path) -> None:
    nonexistent = tmp_path / "nonexistent_dir"
    with pytest.raises(ValueError, match="Repository directory does not exist"):
        ReviewConfig(repository=nonexistent)


def test_validation_invalid_repository_file(tmp_path: Path) -> None:
    file_path = tmp_path / "some_file.txt"
    file_path.write_text("content", encoding="utf-8")
    with pytest.raises(ValueError, match="Repository path is not a directory"):
        ReviewConfig(repository=file_path)


def test_validation_invalid_provider(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Unknown provider"):
        ReviewConfig(repository=tmp_path, provider="invalid-provider")  # type: ignore[arg-type]


def test_validation_invalid_profile(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Unknown review profile"):
        ReviewConfig(repository=tmp_path, profiles=["unknown-profile"])  # type: ignore[list-item]


def test_validation_invalid_output_format(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Unknown output format"):
        ReviewConfig(repository=tmp_path, output_format="xml")  # type: ignore[arg-type]


def test_validation_invalid_fail_on(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Unknown fail-on threshold"):
        ReviewConfig(repository=tmp_path, fail_on="extreme")  # type: ignore[arg-type]


def test_resolve_review_config_conflicting_providers(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Choose only one of --gemini, --openrouter, or --ollama."):
        resolve_review_config(
            repository=tmp_path,
            gemini=True,
            openrouter=True,
        )


def test_resolve_review_config_cli_precedence(tmp_path: Path) -> None:
    config = resolve_review_config(
        repository=tmp_path,
        openrouter=True,
        model="custom-model",
        profile=["architecture", "security"],
        format="json",
        fail_on="high",
        trust_repo_env=True,
        trust_repo_config=True,
    )

    assert config.provider == LLMProviderName.OPENROUTER
    assert config.model == "custom-model"
    assert config.profiles == [ReviewProfile.ARCHITECTURE, ReviewProfile.SECURITY]
    assert config.output_format == OutputFormat.JSON
    assert config.fail_on == FailureThreshold.HIGH
    assert config.trust_repo_env is True
    assert config.trust_repo_config is True


def test_provider_propagation(tmp_path: Path) -> None:
    config = ReviewConfig(
        repository=tmp_path,
        provider=LLMProviderName.OPENROUTER,
        model="custom-model",
    )
    llm_config = config.build_llm_config()

    assert llm_config.provider == LLMProviderName.OPENROUTER
    assert llm_config.model == "custom-model"


def test_profile_propagation_to_runner(tmp_path: Path) -> None:
    config = ReviewConfig(
        repository=tmp_path,
        profiles=[ReviewProfile.QUALITY],
    )
    mock_provider = MagicMock(spec=LLMProvider)
    runner = ReviewRunner(config, llm=mock_provider)
    agent_runner = runner.create_agent_runner()

    assert agent_runner.profile == "quality"
    agent_names = [a.name for a in agent_runner.registry.all()]
    assert "architecture" in agent_names
    assert "code-quality" in agent_names
    assert "maintainability" in agent_names
    assert "api-design" in agent_names
    assert "performance" not in agent_names


def test_policy_propagation(tmp_path: Path) -> None:
    config = ReviewConfig(
        repository=tmp_path,
        fail_on=FailureThreshold.HIGH,
    )
    policy = ReviewPolicy(fail_on=config.fail_on)
    evaluator = ReviewPolicyEvaluator()

    high_finding = SynthesizedFinding(
        id="f1",
        finding_ids=["f1"],
        title="High finding",
        summary="Summary",
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.HIGH,
    )
    result = evaluator.evaluate([high_finding], policy)

    assert result.passed is False
    assert result.matching_finding_ids == ["f1"]


def test_terminal_and_json_output_consistency(tmp_path: Path) -> None:
    finding = SynthesizedFinding(
        id="rel:1",
        finding_ids=["rel:1"],
        title="Timeout issue",
        summary="Connection timeout missing",
        category=FindingCategory.RELIABILITY,
        severity=FindingSeverity.HIGH,
    )
    report = FinalReviewReport(
        repository="test-repo",
        summary="Review complete",
        findings=[finding],
        statistics=ReviewStatistics(
            agents_executed=4,
            raw_findings=1,
            consolidated_findings=1,
            themes=0,
        ),
    )

    formatter = ReportFormatter()
    term_output = formatter.format_terminal(report)
    json_output = formatter.format_json(report)
    data = json.loads(json_output)

    assert "Timeout issue" in term_output
    assert data["findings"][0]["title"] == "Timeout issue"
    assert data["findings"][0]["severity"] == "high"
    assert data["findings"][0]["finding_ids"] == ["rel:1"]


def test_resolve_review_config_vertex_ai_flags(tmp_path: Path) -> None:
    config = resolve_review_config(
        repository=tmp_path,
        vertex_ai=True,
        vertex_project="my-proj",
        vertex_location="europe-west1",
    )
    assert config.provider == LLMProviderName.VERTEX_AI
    assert config.vertex_project == "my-proj"
    assert config.vertex_location == "europe-west1"


def test_resolve_review_config_gemini_and_vertex_ai_upgrades(tmp_path: Path) -> None:
    config = resolve_review_config(
        repository=tmp_path,
        gemini=True,
        vertex_ai=True,
        vertex_project="upgraded-proj",
    )
    assert config.provider == LLMProviderName.VERTEX_AI
    assert config.vertex_project == "upgraded-proj"


def test_resolve_review_config_vertex_ai_conflicts(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Choose only one"):
        resolve_review_config(repository=tmp_path, vertex_ai=True, openrouter=True)
    with pytest.raises(ValueError, match="Choose only one"):
        resolve_review_config(repository=tmp_path, vertex_ai=True, ollama=True)


def test_resolve_review_config_zdr_guards_and_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ERB_OPENROUTER_ZDR", raising=False)
    monkeypatch.delenv("ERB_OPENROUTER_MODEL", raising=False)

    # 1. Explicit zdr=True rejected for non-OpenRouter providers
    for provider_kwargs in (
        {"gemini": True},
        {"vertex_ai": True},
        {"ollama": True},
    ):
        with pytest.raises(
            LLMConfigurationError, match="--zdr is only supported with --openrouter"
        ):
            resolve_review_config(repository=tmp_path, zdr=True, **provider_kwargs)

    # 2. Ambient ERB_OPENROUTER_ZDR=1 does not fail or apply to non-OpenRouter providers
    monkeypatch.setenv("ERB_OPENROUTER_ZDR", "1")
    gemini_cfg = resolve_review_config(repository=tmp_path, gemini=True)
    assert gemini_cfg.provider == LLMProviderName.GEMINI
    assert gemini_cfg.zdr is False
    assert gemini_cfg.build_llm_config().openrouter_zdr is False

    # 3. ERB_OPENROUTER_ZDR=1 applies to OpenRouter with paid model and propagates to LLMConfig
    or_cfg = resolve_review_config(
        repository=tmp_path,
        openrouter=True,
        model="anthropic/claude-3.5-sonnet",
    )
    assert or_cfg.zdr is True
    assert or_cfg.build_llm_config().openrouter_zdr is True

    # 4. :free and openrouter/free models rejected when ZDR is enabled
    for free_model in ("cohere/north-mini-code:free", "openrouter/free"):
        with pytest.raises(LLMConfigurationError, match="cannot be used with ':free' models"):
            resolve_review_config(
                repository=tmp_path,
                openrouter=True,
                model=free_model,
            )

    # 5. Falsey env values keep zdr disabled
    for false_val in ("0", "false", "no", ""):
        monkeypatch.setenv("ERB_OPENROUTER_ZDR", false_val)
        cfg = resolve_review_config(
            repository=tmp_path,
            openrouter=True,
            model="cohere/north-mini-code:free",
        )
        assert cfg.zdr is False

    # 6. Truthy env values enable zdr
    for true_val in ("1", "true", "YES"):
        monkeypatch.setenv("ERB_OPENROUTER_ZDR", true_val)
        cfg = resolve_review_config(
            repository=tmp_path,
            openrouter=True,
            model="anthropic/claude-3.5-sonnet",
        )
        assert cfg.zdr is True

    # 7. Invalid ERB_OPENROUTER_ZDR raises LLMConfigurationError
    monkeypatch.setenv("ERB_OPENROUTER_ZDR", "maybe")
    with pytest.raises(LLMConfigurationError, match="Invalid ERB_OPENROUTER_ZDR"):
        resolve_review_config(repository=tmp_path, openrouter=True)
