from __future__ import annotations

import pytest

from erboard.llm.config import LLMProviderName
from erboard.llm.defaults import DEFAULT_MAX_RETRIES, DEFAULT_TIMEOUT_SECONDS
from erboard.llm.errors import LLMConfigurationError
from erboard.llm.settings import get_provider_max_retries, get_provider_timeout


def test_provider_timeout_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ERB_LLM_TIMEOUT_SECONDS", raising=False)

    assert (
        get_provider_timeout(LLMProviderName.GEMINI)
        == DEFAULT_TIMEOUT_SECONDS[LLMProviderName.GEMINI]
    )
    assert (
        get_provider_timeout(LLMProviderName.OPENROUTER)
        == DEFAULT_TIMEOUT_SECONDS[LLMProviderName.OPENROUTER]
    )
    assert (
        get_provider_timeout(LLMProviderName.OLLAMA)
        == DEFAULT_TIMEOUT_SECONDS[LLMProviderName.OLLAMA]
    )
    assert get_provider_timeout(LLMProviderName.OLLAMA) == 300.0


def test_provider_timeout_custom(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ERB_LLM_TIMEOUT_SECONDS", "45.5")

    assert get_provider_timeout(LLMProviderName.GEMINI) == 45.5
    assert get_provider_timeout(LLMProviderName.OLLAMA) == 45.5


def test_provider_timeout_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    for invalid in ["0", "-10", "abc", ""]:
        monkeypatch.setenv("ERB_LLM_TIMEOUT_SECONDS", invalid)
        if not invalid:
            # Empty should fall back to default
            assert get_provider_timeout(LLMProviderName.GEMINI) == 60.0
        else:
            with pytest.raises(LLMConfigurationError, match="Must be a positive number"):
                get_provider_timeout(LLMProviderName.GEMINI)


def test_provider_max_retries_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ERB_LLM_MAX_RETRIES", raising=False)
    assert get_provider_max_retries() == DEFAULT_MAX_RETRIES
    assert get_provider_max_retries() == 2


def test_provider_max_retries_custom(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ERB_LLM_MAX_RETRIES", "5")
    assert get_provider_max_retries() == 5

    monkeypatch.setenv("ERB_LLM_MAX_RETRIES", "0")
    assert get_provider_max_retries() == 0


def test_provider_max_retries_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    for invalid in ["-1", "abc"]:
        monkeypatch.setenv("ERB_LLM_MAX_RETRIES", invalid)
        with pytest.raises(LLMConfigurationError, match="Must be a non-negative integer"):
            get_provider_max_retries()


def test_load_layered_env_global_fallback(
    tmp_path: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pathlib import Path

    from erboard.llm.settings import get_provider_api_key, load_layered_env

    erb_home = Path(str(tmp_path))
    monkeypatch.setenv("ERB_HOME", str(erb_home))
    monkeypatch.delenv("ERB_GEMINI_API_KEY", raising=False)

    global_env = erb_home / ".erboard" / ".env"
    global_env.parent.mkdir(parents=True, exist_ok=True)
    global_env.write_text("ERB_GEMINI_API_KEY=global-secret-key\n", encoding="utf-8")

    load_layered_env()

    assert get_provider_api_key(LLMProviderName.GEMINI) == "global-secret-key"


def test_load_layered_env_repo_override(
    tmp_path: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pathlib import Path

    from erboard.llm.settings import get_provider_api_key, load_layered_env

    erb_home = Path(str(tmp_path)) / "home"
    monkeypatch.setenv("ERB_HOME", str(erb_home))
    monkeypatch.delenv("ERB_GEMINI_API_KEY", raising=False)

    global_env = erb_home / ".erboard" / ".env"
    global_env.parent.mkdir(parents=True, exist_ok=True)
    global_env.write_text("ERB_GEMINI_API_KEY=from-global\n", encoding="utf-8")

    repo_dir = Path(str(tmp_path)) / "repo"
    repo_dir.mkdir(parents=True, exist_ok=True)
    (repo_dir / ".env").write_text("ERB_GEMINI_API_KEY=from-repo\n", encoding="utf-8")

    # First load global
    load_layered_env()
    assert get_provider_api_key(LLMProviderName.GEMINI) == "from-global"

    # Now load target repo (should override global)
    load_layered_env(target_repo=repo_dir)
    assert get_provider_api_key(LLMProviderName.GEMINI) == "from-repo"


def test_load_layered_env_process_env_precedence(
    tmp_path: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pathlib import Path

    from erboard.llm.settings import get_provider_api_key, load_layered_env

    erb_home = Path(str(tmp_path)) / "home"
    monkeypatch.setenv("ERB_HOME", str(erb_home))

    global_env = erb_home / ".erboard" / ".env"
    global_env.parent.mkdir(parents=True, exist_ok=True)
    global_env.write_text("ERB_GEMINI_API_KEY=from-global\n", encoding="utf-8")

    repo_dir = Path(str(tmp_path)) / "repo"
    repo_dir.mkdir(parents=True, exist_ok=True)
    (repo_dir / ".env").write_text("ERB_GEMINI_API_KEY=from-repo\n", encoding="utf-8")

    # Explicit shell export should win over both
    monkeypatch.setenv("ERB_GEMINI_API_KEY", "from-process")
    load_layered_env(target_repo=repo_dir)

    assert get_provider_api_key(LLMProviderName.GEMINI) == "from-process"


def test_save_global_env_vars_preserves_and_updates(
    tmp_path: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pathlib import Path

    from erboard.llm.settings import get_global_env_path, save_global_env_vars

    erb_home = Path(str(tmp_path))
    monkeypatch.setenv("ERB_HOME", str(erb_home))

    # Initial write
    save_global_env_vars(
        {
            "ERB_GEMINI_API_KEY": "initial-key",
            "ERB_LLM_MODEL": "gemini-3.1-flash-lite",
        }
    )

    env_path = get_global_env_path()
    assert env_path.is_file()
    content = env_path.read_text(encoding="utf-8")
    assert "ERB_GEMINI_API_KEY=initial-key" in content
    assert "ERB_LLM_MODEL=gemini-3.1-flash-lite" in content

    # Partial update: update key, leave model untouched
    save_global_env_vars({"ERB_GEMINI_API_KEY": "updated-key"})
    content2 = env_path.read_text(encoding="utf-8")
    assert "ERB_GEMINI_API_KEY=updated-key" in content2
    assert "ERB_LLM_MODEL=gemini-3.1-flash-lite" in content2


def test_prompt_and_save_api_key(
    tmp_path: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    from pathlib import Path
    from unittest.mock import patch

    from erboard.llm.config import LLMConfig, LLMProviderName
    from erboard.llm.settings import get_global_env_path, prompt_and_save_api_key

    erb_home = Path(str(tmp_path))
    monkeypatch.setenv("ERB_HOME", str(erb_home))
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)

    config = LLMConfig(provider=LLMProviderName.GEMINI, model="gemini-test")
    assert config.api_key is None

    with patch("typer.prompt", return_value="user-entered-gemini-key"):
        updated_config = prompt_and_save_api_key(config)

    assert updated_config.api_key == "user-entered-gemini-key"
    env_path = get_global_env_path()
    assert env_path.is_file()
    assert "ERB_GEMINI_API_KEY=user-entered-gemini-key" in env_path.read_text(encoding="utf-8")


def test_no_prompt_under_ci_or_non_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import patch

    from erboard.llm.config import LLMConfig, LLMProviderName
    from erboard.llm.settings import prompt_and_save_api_key

    config = LLMConfig(provider=LLMProviderName.GEMINI, model="gemini-test")
    with patch("typer.prompt") as mock_prompt:
        res = prompt_and_save_api_key(config)
        assert res.api_key is None
        mock_prompt.assert_not_called()
