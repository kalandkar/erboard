from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from erboard.llm.config import LLMConfig, LLMProviderName, normalize_thinking_level
from erboard.llm.configuration import build_llm_config
from erboard.llm.errors import LLMConfigurationError
from erboard.policy.models import FailureThreshold
from erboard.reporting.models import OutputFormat
from erboard.review.profiles import ReviewProfile
from erboard.review.skip import parse_skip_agents

_NON_OPENROUTER_ZDR_ERROR = (
    "--zdr is only supported with --openrouter. For Vertex AI Zero Data Retention, "
    "see https://erboard.pages.dev/docs/providers-and-models/; for 100% local "
    "offline execution, use --ollama."
)


def is_free_openrouter_model(model: str) -> bool:
    """Return True if an OpenRouter model uses a free endpoint incompatible with ZDR."""
    normalized = model.strip().lower()
    return normalized.endswith(":free") or normalized == "openrouter/free"


def _free_model_zdr_error(model: str) -> str:
    return (
        f"OpenRouter Zero Data Retention (--zdr) cannot be used with ':free' models "
        f"('{model}'), as free endpoints do not support ZDR. Please specify a paid "
        "ZDR-compatible model using '--model <model>' (e.g., 'anthropic/claude-sonnet-5.5' "
        "or 'google/gemini-3.5-flash-lite')."
    )


class ReviewConfig(BaseModel):
    """Canonical, immutable review configuration.

    Serves as the authoritative single source of truth for the review pipeline,
    including provider selection, model selection, profile resolution,
    policy evaluation thresholds, and report formatting.
    """

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    repository: Path
    provider: LLMProviderName = LLMProviderName.GEMINI
    model: str | None = None
    vertex_project: str | None = None
    vertex_location: str | None = None
    zdr: bool = False
    thinking_level: str | None = None
    profiles: list[ReviewProfile] = Field(default_factory=lambda: [ReviewProfile.AUTO])
    skip: list[str] = Field(default_factory=list)
    agent_config: Path | None = None
    trust_repo_env: bool = False
    trust_repo_config: bool = False
    output_format: OutputFormat = OutputFormat.TERMINAL
    fail_on: FailureThreshold = FailureThreshold.NONE
    output: Path | None = None
    progress: bool = True
    debug: bool = False
    serve: bool | None = None
    refresh_ui: bool = False
    include_hiring_signals: bool = False

    @field_validator("repository", mode="before")
    @classmethod
    def _validate_repository(cls, v: Any) -> Path:
        path = Path(v).resolve() if isinstance(v, (str, Path)) else v
        if not isinstance(path, Path):
            raise ValueError(f"Invalid repository path type: {type(v)}")
        if not path.exists():
            raise ValueError(f"Repository directory does not exist: {path}")
        if not path.is_dir():
            raise ValueError(f"Repository path is not a directory: {path}")
        return path

    @field_validator("provider", mode="before")
    @classmethod
    def _validate_provider(cls, v: Any) -> LLMProviderName:
        if v is None:
            return LLMProviderName.GEMINI
        if isinstance(v, str):
            try:
                return LLMProviderName(v.lower())
            except ValueError:
                valid_providers = ", ".join(p.value for p in LLMProviderName)
                raise ValueError(
                    f"Unknown provider '{v}'. Valid providers are: {valid_providers}"
                ) from None
        return v

    @field_validator("profiles", mode="before")
    @classmethod
    def _validate_profiles(cls, v: Any) -> list[ReviewProfile]:
        if v is None:
            return [ReviewProfile.AUTO]
        if isinstance(v, (ReviewProfile, str)):
            raw_items = [v]
        elif isinstance(v, Sequence):
            raw_items = list(v)
        else:
            raise ValueError(f"Invalid profile type: {type(v)}")

        resolved: list[ReviewProfile] = []
        for item in raw_items:
            if isinstance(item, ReviewProfile):
                if item not in resolved:
                    resolved.append(item)
            elif isinstance(item, str):
                for part in item.split(","):
                    cleaned = part.strip()
                    if not cleaned:
                        continue
                    try:
                        p = ReviewProfile(cleaned.lower())
                    except ValueError:
                        valid = ", ".join(rp.value for rp in ReviewProfile)
                        raise ValueError(
                            f"Unknown review profile '{cleaned}'. Valid profiles are: {valid}"
                        ) from None
                    if p not in resolved:
                        resolved.append(p)
            else:
                raise ValueError(f"Invalid profile type: {type(item)}")

        if not resolved:
            return [ReviewProfile.AUTO]
        return resolved

    @field_validator("skip", mode="before")
    @classmethod
    def _validate_skip(cls, v: Any) -> list[str]:
        if v is None:
            return []
        if isinstance(v, str):
            v = [v]
        return parse_skip_agents(v)

    @field_validator("agent_config", mode="before")
    @classmethod
    def _validate_agent_config(cls, v: Any) -> Path | None:
        if v is None:
            return None
        return Path(v).resolve() if isinstance(v, (str, Path)) else v

    @field_validator("output_format", mode="before")
    @classmethod
    def _validate_output_format(cls, v: Any) -> OutputFormat:
        if v is None:
            return OutputFormat.TERMINAL
        if isinstance(v, str):
            try:
                return OutputFormat(v.lower())
            except ValueError:
                raise ValueError(f"Unknown output format '{v}'.") from None
        return v

    @field_validator("fail_on", mode="before")
    @classmethod
    def _validate_fail_on(cls, v: Any) -> FailureThreshold:
        if v is None:
            return FailureThreshold.NONE
        if isinstance(v, str):
            try:
                return FailureThreshold(v.lower())
            except ValueError:
                raise ValueError(f"Unknown fail-on threshold '{v}'.") from None
        return v

    @field_validator("thinking_level", mode="before")
    @classmethod
    def _validate_thinking_level(cls, v: Any) -> str | None:
        try:
            return normalize_thinking_level(v, label="thinking-level")
        except ValueError as exc:
            raise LLMConfigurationError(str(exc)) from exc

    @model_validator(mode="after")
    def _validate_zdr_constraints(self) -> ReviewConfig:
        if self.zdr:
            if self.provider != LLMProviderName.OPENROUTER:
                raise LLMConfigurationError(_NON_OPENROUTER_ZDR_ERROR)
            if self.model is not None and is_free_openrouter_model(self.model):
                raise LLMConfigurationError(_free_model_zdr_error(self.model))
        return self

    @property
    def profile_names(self) -> list[str]:
        return [p.value if hasattr(p, "value") else str(p) for p in self.profiles]

    @property
    def profile_str(self) -> str:
        return ",".join(self.profile_names)

    def build_llm_config(self) -> LLMConfig:
        """Create the underlying LLM configuration from this review configuration."""
        return build_llm_config(
            provider=self.provider,
            model=self.model,
            vertex_project=self.vertex_project,
            vertex_location=self.vertex_location,
            openrouter_zdr=self.zdr,
            thinking_level=self.thinking_level,
            debug=self.debug,
        )


def resolve_review_config(
    *,
    repository: Path | str,
    format: OutputFormat | str = OutputFormat.TERMINAL,
    fail_on: FailureThreshold | str = FailureThreshold.NONE,
    output: Path | str | None = None,
    gemini: bool = False,
    vertex_ai: bool = False,
    vertex: bool = False,
    openrouter: bool = False,
    ollama: bool = False,
    provider: LLMProviderName | str | None = None,
    vertex_project: str | None = None,
    vertex_location: str | None = None,
    zdr: bool = False,
    model: str | None = None,
    thinking_level: str | None = None,
    profile: list[ReviewProfile] | ReviewProfile | Sequence[str] | str | None = None,
    progress: bool = True,
    debug: bool = False,
    skip: Sequence[str] | str | None = None,
    agent_config: Path | str | None = None,
    trust_repo_env: bool = False,
    trust_repo_config: bool = False,
    serve: bool | None = None,
    refresh_ui: bool = False,
    include_hiring_signals: bool | None = None,
    hiring_signals: bool | None = None,
) -> ReviewConfig:
    """Resolve and validate raw options into a canonical ReviewConfig."""
    is_vertex = vertex_ai or vertex
    if is_vertex and openrouter:
        raise ValueError("Choose only one of --vertex-ai, --openrouter, or --ollama.")
    if is_vertex and ollama:
        raise ValueError("Choose only one of --vertex-ai, --openrouter, or --ollama.")
    if gemini and openrouter:
        raise ValueError("Choose only one of --gemini, --openrouter, or --ollama.")
    if gemini and ollama:
        raise ValueError("Choose only one of --gemini, --openrouter, or --ollama.")
    if openrouter and ollama:
        raise ValueError("Choose only one of --gemini, --openrouter, or --ollama.")

    cmd_provider: LLMProviderName | None = None
    if is_vertex:
        cmd_provider = LLMProviderName.VERTEX_AI
    elif gemini:
        cmd_provider = LLMProviderName.GEMINI
    elif openrouter:
        cmd_provider = LLMProviderName.OPENROUTER
    elif ollama:
        cmd_provider = LLMProviderName.OLLAMA

    selected_provider: LLMProviderName | str = (
        cmd_provider if cmd_provider else (provider or LLMProviderName.GEMINI)
    )

    resolved_output = Path(output).resolve() if output is not None else None

    profiles_input: list[Any] | None = None
    if profile is not None:
        if isinstance(profile, (list, tuple)):
            profiles_input = list(profile)
        else:
            profiles_input = [profile]

    repo_path = Path(repository)
    if repo_path.is_dir():
        from erboard.llm.settings import load_layered_env

        load_layered_env(repo_path, trust_repo_env=trust_repo_env)

    from erboard.llm.settings import get_openrouter_zdr, get_provider_model

    try:
        provider_enum: LLMProviderName | None = (
            selected_provider
            if isinstance(selected_provider, LLMProviderName)
            else LLMProviderName(str(selected_provider).lower())
        )
    except ValueError:
        provider_enum = None

    if zdr and provider_enum is not None and provider_enum != LLMProviderName.OPENROUTER:
        raise LLMConfigurationError(_NON_OPENROUTER_ZDR_ERROR)

    resolved_thinking_level: str | None = None
    if thinking_level is not None:
        try:
            resolved_thinking_level = normalize_thinking_level(
                thinking_level, label="thinking-level"
            )
        except ValueError as exc:
            raise LLMConfigurationError(str(exc)) from exc

    resolved_zdr = False
    if provider_enum == LLMProviderName.OPENROUTER:
        resolved_zdr = bool(zdr or get_openrouter_zdr())
        if resolved_zdr:
            effective_model = model or get_provider_model(LLMProviderName.OPENROUTER)
            if is_free_openrouter_model(effective_model):
                raise LLMConfigurationError(_free_model_zdr_error(effective_model))

    chosen_hs = hiring_signals if hiring_signals is not None else include_hiring_signals

    return ReviewConfig(
        repository=repo_path,
        provider=selected_provider,
        model=model,
        thinking_level=resolved_thinking_level,
        vertex_project=vertex_project,
        vertex_location=vertex_location,
        zdr=resolved_zdr,
        profiles=profiles_input if profiles_input is not None else [ReviewProfile.AUTO],
        output_format=format,
        fail_on=fail_on,
        output=resolved_output,
        progress=progress,
        debug=debug,
        skip=skip if skip is not None else [],
        agent_config=agent_config,
        trust_repo_env=trust_repo_env,
        trust_repo_config=trust_repo_config,
        serve=serve,
        refresh_ui=refresh_ui,
        include_hiring_signals=bool(chosen_hs) if chosen_hs is not None else False,
    )
