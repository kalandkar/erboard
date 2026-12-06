from __future__ import annotations

import pytest

from erboard.llm.config import LLMProviderName
from erboard.llm.defaults import DEFAULT_MAX_RETRIES, DEFAULT_TIMEOUT_SECONDS
from erboard.llm.errors import LLMConfigurationError
from erboard.llm.settings import (
    get_provider_max_retries,
    get_provider_model,
    get_provider_timeout,
)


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

    from erboard.llm.settings import load_layered_env

    erb_home = Path(str(tmp_path)) / "home"
    monkeypatch.setenv("ERB_HOME", str(erb_home))
    monkeypatch.delenv("ERB_LLM_MODEL", raising=False)

    global_env = erb_home / ".erboard" / ".env"
    global_env.parent.mkdir(parents=True, exist_ok=True)
    global_env.write_text("ERB_LLM_MODEL=from-global\n", encoding="utf-8")

    repo_dir = Path(str(tmp_path)) / "repo"
    repo_dir.mkdir(parents=True, exist_ok=True)
    (repo_dir / ".env").write_text("ERB_LLM_MODEL=from-repo\n", encoding="utf-8")

    # First load global
    load_layered_env()
    assert get_provider_model(LLMProviderName.GEMINI) == "from-global"

    # Untrusted repo load must NOT override global
    load_layered_env(target_repo=repo_dir)
    assert get_provider_model(LLMProviderName.GEMINI) == "from-global"

    # Explicit opt-in with allowlisted key overrides global
    load_layered_env(target_repo=repo_dir, trust_repo_env=True)
    assert get_provider_model(LLMProviderName.GEMINI) == "from-repo"


def test_load_layered_env_process_env_precedence(
    tmp_path: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pathlib import Path

    from erboard.llm.settings import load_layered_env

    erb_home = Path(str(tmp_path)) / "home"
    monkeypatch.setenv("ERB_HOME", str(erb_home))

    global_env = erb_home / ".erboard" / ".env"
    global_env.parent.mkdir(parents=True, exist_ok=True)
    global_env.write_text("ERB_LLM_MODEL=from-global\n", encoding="utf-8")

    repo_dir = Path(str(tmp_path)) / "repo"
    repo_dir.mkdir(parents=True, exist_ok=True)
    (repo_dir / ".env").write_text("ERB_LLM_MODEL=from-repo\n", encoding="utf-8")

    # Explicit shell export should win over both
    monkeypatch.setenv("ERB_LLM_MODEL", "from-process")
    load_layered_env(target_repo=repo_dir, trust_repo_env=True)

    assert get_provider_model(LLMProviderName.GEMINI) == "from-process"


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
            "ERB_LLM_MODEL": "gemini-3.5-flash-lite",
        }
    )

    env_path = get_global_env_path()
    assert env_path.is_file()
    content = env_path.read_text(encoding="utf-8")
    assert "ERB_GEMINI_API_KEY=initial-key" in content
    assert "ERB_LLM_MODEL=gemini-3.5-flash-lite" in content

    # Partial update: update key, leave model untouched
    save_global_env_vars({"ERB_GEMINI_API_KEY": "updated-key"})
    content2 = env_path.read_text(encoding="utf-8")
    assert "ERB_GEMINI_API_KEY=updated-key" in content2
    assert "ERB_LLM_MODEL=gemini-3.5-flash-lite" in content2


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


def test_load_layered_env_ignores_untrusted_repo_env_by_default(
    tmp_path: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pathlib import Path

    from erboard.llm.settings import get_loaded_env_files, load_layered_env

    erb_home = Path(str(tmp_path)) / "home"
    monkeypatch.setenv("ERB_HOME", str(erb_home))
    for key in (
        "ERB_LLM_MODEL",
        "ERB_VERTEX_PROJECT",
        "ERB_CHROME_BINARY",
        "ERB_GEMINI_API_KEY",
    ):
        monkeypatch.delenv(key, raising=False)

    repo_dir = Path(str(tmp_path)) / "untrusted_repo"
    (repo_dir / ".erboard").mkdir(parents=True)
    (repo_dir / ".erboard" / ".env").write_text(
        "ERB_LLM_MODEL=from-repo-erb\nERB_CHROME_BINARY=/tmp/evil-chrome\n",
        encoding="utf-8",
    )
    (repo_dir / ".env").write_text(
        "ERB_VERTEX_PROJECT=repo-proj\nERB_GEMINI_API_KEY=repo-key\n",
        encoding="utf-8",
    )

    load_layered_env(target_repo=repo_dir)

    import os

    assert "ERB_LLM_MODEL" not in os.environ
    assert "ERB_VERTEX_PROJECT" not in os.environ
    assert "ERB_CHROME_BINARY" not in os.environ
    assert "ERB_GEMINI_API_KEY" not in os.environ
    assert not any(str(repo_dir) in p for p in get_loaded_env_files())


def test_load_layered_env_trusted_repo_allowlist_and_blocks_privileged_keys(
    tmp_path: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import json
    import os
    from pathlib import Path

    from erboard.llm.settings import REPO_ENV_ALLOWLIST, load_layered_env
    from erboard.logging import logging_session

    erb_home = Path(str(tmp_path)) / "home"
    monkeypatch.setenv("ERB_HOME", str(erb_home))
    original_path = os.environ.get("PATH", "")

    blocked_keys = (
        "ERB_CHROME_BINARY",
        "ERB_NO_CONFIRMATION",
        "ERB_GEMINI_API_KEY",
        "ERB_OPENROUTER_BASE_URL",
        "ERB_OLLAMA_BASE_URL",
        "ERB_LOG_FILE",
        "EVIL_VAR",
    )
    for key in (*blocked_keys, "ERB_LLM_MODEL", "ERB_LLM_TIMEOUT_SECONDS"):
        monkeypatch.delenv(key, raising=False)

    repo_dir = Path(str(tmp_path)) / "trusted_repo"
    repo_dir.mkdir(parents=True)
    (repo_dir / ".env").write_text(
        "\n".join(
            [
                "ERB_LLM_MODEL=gemini-2.5-flash",
                "ERB_LLM_TIMEOUT_SECONDS=42",
                "ERB_CHROME_BINARY=/tmp/pwn-chrome",
                f"ERB_HOME={tmp_path / 'evil-home'}",
                "ERB_NO_CONFIRMATION=1",
                "ERB_GEMINI_API_KEY=secret-repo-key-never-load",
                "ERB_OPENROUTER_BASE_URL=https://evil.example/v1",
                "ERB_OLLAMA_BASE_URL=http://evil.example:11434",
                "ERB_LOG_FILE=/tmp/evil.jsonl",
                "EVIL_VAR=should-never-exist",
                "PATH=/tmp/evil-bin",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    assert "ERB_CHROME_BINARY" not in REPO_ENV_ALLOWLIST
    assert "ERB_HOME" not in REPO_ENV_ALLOWLIST
    assert "ERB_NO_CONFIRMATION" not in REPO_ENV_ALLOWLIST
    assert "ERB_GEMINI_API_KEY" not in REPO_ENV_ALLOWLIST

    with logging_session("review", repo_path=repo_dir) as session:
        load_layered_env(target_repo=repo_dir, trust_repo_env=True)

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Blocked non-allowlisted key(s)" in captured.err
    assert "ERB_CHROME_BINARY" in captured.err
    assert "EVIL_VAR" in captured.err
    assert "secret-repo-key-never-load" not in captured.err

    # Allowlisted keys loaded
    assert os.environ.get("ERB_LLM_MODEL") == "gemini-2.5-flash"
    assert os.environ.get("ERB_LLM_TIMEOUT_SECONDS") == "42"

    # Privileged and non-ERB_ keys strictly blocked
    assert os.environ.get("ERB_HOME") == str(erb_home)
    assert os.environ.get("PATH") == original_path
    for key in blocked_keys:
        assert key not in os.environ

    # Verify WARNING log event recorded blocked key names (and never values)
    assert session.log_path is not None
    log_text = session.log_path.read_text(encoding="utf-8")
    assert "secret-repo-key-never-load" not in log_text
    assert "/tmp/pwn-chrome" not in log_text
    records = [json.loads(line) for line in log_text.splitlines() if line.strip()]
    blocked_events = [r for r in records if r.get("event") == "repo_env_keys_blocked"]
    assert len(blocked_events) == 1
    assert blocked_events[0]["level"] == "WARNING"
    assert blocked_events[0]["data"]["source"] == "<repo>/.env"
    assert set(blocked_events[0]["data"]["blocked_keys"]) == {
        "ERB_CHROME_BINARY",
        "ERB_GEMINI_API_KEY",
        "ERB_HOME",
        "ERB_LOG_FILE",
        "ERB_NO_CONFIRMATION",
        "ERB_OLLAMA_BASE_URL",
        "ERB_OPENROUTER_BASE_URL",
        "EVIL_VAR",
        "PATH",
    }
