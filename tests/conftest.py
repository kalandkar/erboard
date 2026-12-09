from __future__ import annotations

import shutil
from collections.abc import Generator
from pathlib import Path

import pytest

from tests.support.cli import build_isolated_env, run_erb_cli
from tests.support.dashboard import ManagedDashboardServer, serve_dashboard
from tests.support.fake_llm import FakeLLMServer, plant_findings


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Automatically apply 'integration' and 'e2e' markers based on test file directories."""
    for item in items:
        fspath = str(item.fspath)
        if "/tests/integration/" in fspath:
            item.add_marker(pytest.mark.integration)
        elif "/tests/e2e/" in fspath:
            item.add_marker(pytest.mark.e2e)


@pytest.fixture(autouse=True)
def _disable_typer_force_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent Typer/Rich from forcing ANSI escape sequences under CI env vars."""
    import typer.rich_utils

    monkeypatch.setattr(typer.rich_utils, "FORCE_TERMINAL", False)
    monkeypatch.setattr(typer.rich_utils, "MAX_WIDTH", None)
    monkeypatch.setenv("_TYPER_FORCE_DISABLE_TERMINAL", "1")
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    monkeypatch.delenv("PY_COLORS", raising=False)
    monkeypatch.delenv("TTY_COMPATIBLE", raising=False)


@pytest.fixture(autouse=True)
def _isolate_erb_home(
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Prevent tests from reading or writing the developer's real ~/.erboard/ directory."""
    sandbox_home = tmp_path_factory.mktemp("erb-home")
    monkeypatch.setenv("HOME", str(sandbox_home))
    monkeypatch.setenv("USERPROFILE", str(sandbox_home))
    monkeypatch.delenv("ERB_HOME", raising=False)


@pytest.fixture
def fake_llm() -> Generator[FakeLLMServer]:
    """Start an isolated loopback FakeLLMServer on an ephemeral port."""
    server = FakeLLMServer(host="127.0.0.1", port=0)
    server.start()
    try:
        yield server
    finally:
        server.stop()


@pytest.fixture
def fake_llm_planted(fake_llm: FakeLLMServer) -> FakeLLMServer:
    """FakeLLMServer pre-configured to return defects for planted-issues fixture."""
    plant_findings(fake_llm)
    return fake_llm


@pytest.fixture
def isolated_env(
    tmp_path: Path,
    fake_llm: FakeLLMServer,
) -> dict[str, str]:
    """Provide a pristine environment dict pointing to tmp_path and fake_llm."""
    return build_isolated_env(tmp_path, fake_llm_url=fake_llm.base_url)


@pytest.fixture
def dashboard(
    tmp_path: Path,
    fake_llm_planted: FakeLLMServer,
) -> Generator[tuple[ManagedDashboardServer, Path]]:
    """Run an isolated review against planted-issues, then serve the generated report directory."""
    repo_src = Path("evals/fixtures/planted-issues").resolve()
    repo_copy = tmp_path / "planted-issues"
    shutil.copytree(repo_src, repo_copy)

    env = build_isolated_env(tmp_path, fake_llm_url=fake_llm_planted.base_url)

    res = run_erb_cli(
        ["--ollama", "review", str(repo_copy), "-y", "--no-serve"],
        env=env,
        timeout=45.0,
    )
    assert res.returncode in (0, 1), f"Review setup failed: stderr={res.stderr}"

    erb_home = Path(env["ERB_HOME"])
    reports_dir = erb_home / ".erboard" / "reports" / "planted-issues"
    assert reports_dir.is_dir(), f"Report directory {reports_dir} was not created"

    server = serve_dashboard(reports_dir, host="127.0.0.1")
    try:
        yield server, reports_dir
    finally:
        server.stop()
