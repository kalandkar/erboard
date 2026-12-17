from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

# Clean subprocess script invocation that works with or without installed entry points
ERB_ENTRY_CMD = [
    sys.executable,
    "-c",
    "import sys; from erboard.cli import app; sys.exit(app())",
]


def build_isolated_env(
    base_dir: Path,
    fake_llm_url: str | None = None,
    extra_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Build a completely isolated environment stripped of host credentials and CI flags."""
    env: dict[str, str] = {}

    # Copy safe system environment variables
    for key in (
        "PATH",
        "SYSTEMROOT",
        "COMSPEC",
        "TERM",
        "LANG",
        "LC_ALL",
        "USER",
        "LOGNAME",
        "TMPDIR",
        "TEMP",
        "TMP",
        "VIRTUAL_ENV",
    ):
        if key in os.environ:
            env[key] = os.environ[key]

    # Ensure virtual environment python/bin is at the front of PATH
    venv_bin = str(Path(sys.executable).parent)
    if "PATH" in env:
        if venv_bin not in env["PATH"]:
            env["PATH"] = f"{venv_bin}{os.pathsep}{env['PATH']}"
    else:
        env["PATH"] = venv_bin

    # Set isolated HOME and ERB_HOME
    home_dir = base_dir / "home"
    home_dir.mkdir(parents=True, exist_ok=True)
    erb_home = base_dir / "erb_home"
    erb_home.mkdir(parents=True, exist_ok=True)

    env["HOME"] = str(home_dir)
    env["USERPROFILE"] = str(home_dir)
    env["ERB_HOME"] = str(erb_home)
    env["NO_COLOR"] = "1"
    env["PYTHONUNBUFFERED"] = "1"

    # Default LLM parameters
    if fake_llm_url:
        env["ERB_OLLAMA_BASE_URL"] = fake_llm_url
        env["ERB_OLLAMA_MODEL"] = "fake-model"
    env["ERB_LLM_MAX_RETRIES"] = "0"
    env["ERB_LLM_TIMEOUT_SECONDS"] = "30"

    # Explicitly ensure NO leaked secrets, provider keys, or pytest/CI sniffers
    for prefix in ("ERB_", "GOOGLE_", "GEMINI_", "OPENROUTER_", "OLLAMA_"):
        for k in list(env.keys()):
            if k.startswith(prefix) and k not in (
                "ERB_HOME",
                "ERB_OLLAMA_BASE_URL",
                "ERB_OLLAMA_MODEL",
                "ERB_LLM_MAX_RETRIES",
                "ERB_LLM_TIMEOUT_SECONDS",
            ):
                env.pop(k, None)

    env.pop("CI", None)
    env.pop("PYTEST_CURRENT_TEST", None)

    if extra_env:
        env.update(extra_env)

    return env


def run_erb_cli(
    args: list[str],
    *,
    cwd: Path | str | None = None,
    base_dir: Path | None = None,
    fake_llm_url: str | None = None,
    extra_env: dict[str, str] | None = None,
    env: dict[str, str] | None = None,
    timeout: float = 60.0,
    check: bool = False,
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run `erboard` CLI black-box as an isolated OS process."""
    if env is None:
        if base_dir is None:
            raise ValueError("base_dir must be provided if env is not explicitly given.")
        resolved_env = build_isolated_env(
            base_dir,
            fake_llm_url=fake_llm_url,
            extra_env=extra_env,
        )
    else:
        resolved_env = env

    cmd = list(ERB_ENTRY_CMD) + args
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        env=resolved_env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=check,
        input=input_text,
    )


def spawn_erb_cli(
    args: list[str],
    *,
    cwd: Path | str | None = None,
    base_dir: Path | None = None,
    fake_llm_url: str | None = None,
    extra_env: dict[str, str] | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.Popen[str]:
    """Spawn an `erboard` CLI subprocess for signal or lifecycle testing."""
    if env is None:
        if base_dir is None:
            raise ValueError("base_dir must be provided if env is not explicitly given.")
        resolved_env = build_isolated_env(
            base_dir,
            fake_llm_url=fake_llm_url,
            extra_env=extra_env,
        )
    else:
        resolved_env = env

    cmd = list(ERB_ENTRY_CMD) + args
    return subprocess.Popen(
        cmd,
        cwd=str(cwd) if cwd else None,
        env=resolved_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
