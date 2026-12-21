from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from typer.testing import CliRunner

from erboard.cli import app
from erboard.llm.config import LLMConfig, LLMProviderName
from erboard.llm.errors import (
    AuthCircuitBreakerError,
    VertexConfigurationError,
)
from erboard.llm.factory import create_llm_provider
from erboard.llm.providers.gemini import GeminiProvider, _format_gemini_error
from erboard.llm.settings import get_env_source, load_layered_env, prompt_and_save_api_key
from erboard.llm.vertex_diagnostics import (
    VertexAuthState,
    explain_vertex_error,
    format_auth_line,
    format_vertex_unconfigured_panel,
    is_non_retryable_auth_error,
    mask_key,
    resolve_vertex_auth,
)


# Test 1: No project, no key => none; raises VertexConfigurationError containing Method 1 and 2
def test_no_project_no_key_raises_vertex_config_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ERB_VERTEX_PROJECT", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.delenv("ERB_VERTEX_API_KEY", raising=False)
    monkeypatch.delenv("ERB_GEMINI_API_KEY", raising=False)

    config = LLMConfig(provider=LLMProviderName.VERTEX_AI)
    state = resolve_vertex_auth(config)
    assert state.mode == "none"

    with pytest.raises(VertexConfigurationError):
        create_llm_provider(config)

    panel = format_vertex_unconfigured_panel(state)
    assert "Method 1" in panel
    assert "Method 2" in panel
    assert "✗ Vertex AI is not configured" in panel


# Test 2: Only ERB_GEMINI_API_KEY set with Vertex requested => none, ignored_gemini_key=True
def test_only_gemini_key_set_with_vertex_requested(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ERB_VERTEX_PROJECT", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.delenv("ERB_VERTEX_API_KEY", raising=False)
    monkeypatch.setenv("ERB_GEMINI_API_KEY", "AQ.test-express-key-in-gemini-slot")

    config = LLMConfig(provider=LLMProviderName.VERTEX_AI)
    state = resolve_vertex_auth(config)
    assert state.mode == "none"
    assert state.ignored_gemini_key is True

    panel = format_vertex_unconfigured_panel(state)
    assert "ERB_GEMINI_API_KEY is set, but it is a Google AI Studio key" in panel

    # Ensure key is never passed to GeminiProvider
    with pytest.raises(VertexConfigurationError):
        create_llm_provider(config)


# Test 3: --gemini with an AQ.-prefixed key (no --vertex-ai) => uses AI Studio strictly
def test_gemini_with_aq_key_uses_ai_studio_strictly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api_key = "AQ.dummy-key-1234abcd"
    monkeypatch.delenv("ERB_VERTEX_PROJECT", raising=False)
    monkeypatch.delenv("ERB_VERTEX_API_KEY", raising=False)
    monkeypatch.setenv("ERB_GEMINI_API_KEY", api_key)

    config = LLMConfig(
        provider=LLMProviderName.GEMINI,
        api_key=api_key,
        model="gemini-3.5-flash-lite",
    )
    with patch("google.genai.Client") as mock_client:
        provider = create_llm_provider(config)
        assert isinstance(provider, GeminiProvider)
        assert provider.vertexai is False
        assert provider.project is None
        assert provider.api_key == api_key
        mock_client.assert_called_once()
        assert "vertexai" not in mock_client.call_args.kwargs
        assert mock_client.call_args.kwargs.get("api_key") == api_key

    auth_line = format_auth_line("gemini", config=config)
    assert auth_line == "Auth: Gemini · API key configured via ERB_GEMINI_API_KEY"
    assert api_key not in auth_line
    assert mask_key(api_key) not in auth_line


# Test 4: --gemini --vertex-ai => Vertex used, one-line note printed
def test_gemini_and_vertex_ai_both_given_vertex_wins(
    tmp_path: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ERB_VERTEX_PROJECT", "mock-project-for-test")
    monkeypatch.setenv("ERB_HOME", str(tmp_path))
    runner = CliRunner()

    result = runner.invoke(
        app,
        ["review", str(tmp_path), "--gemini", "--vertex-ai", "--format", "json"],
    )
    note = "Note: --gemini and --vertex-ai both given; using Vertex AI."
    assert note in result.output or (result.stderr and note in result.stderr)


# Test 5: Project + key both set => adc_project, api_key is None
def test_project_and_key_both_set_project_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ERB_VERTEX_PROJECT", "my-project-123")
    monkeypatch.setenv("ERB_VERTEX_API_KEY", "AQ.my-key-456")

    config = LLMConfig(
        provider=LLMProviderName.VERTEX_AI,
        vertex_project="my-project-123",
        api_key="AQ.my-key-456",
    )
    state = resolve_vertex_auth(config)
    assert state.mode == "adc_project"
    assert state.project == "my-project-123"

    with patch("google.genai.Client") as mock_client:
        provider = create_llm_provider(config)
        assert isinstance(provider, GeminiProvider)
        assert provider.vertexai is True
        assert provider.project == "my-project-123"
        assert provider.api_key is None
        mock_client.assert_called_once()
        assert mock_client.call_args.kwargs.get("api_key") is None

    auth_line = format_auth_line("vertex-ai", config=config)
    assert "my-project-123" not in auth_line
    assert "ADC project configured" in auth_line
    assert "API key ignored" in auth_line


# Test 6: Precedence (flag > ERB_VERTEX_PROJECT > GOOGLE_CLOUD_PROJECT) and layered env tracking
def test_project_precedence_and_layered_env_sources(
    tmp_path: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    erb_home = Path(str(tmp_path)) / "home"
    monkeypatch.setenv("ERB_HOME", str(erb_home))
    monkeypatch.delenv("ERB_VERTEX_PROJECT", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)

    global_env = erb_home / ".erboard" / ".env"
    global_env.parent.mkdir(parents=True, exist_ok=True)
    global_env.write_text("ERB_VERTEX_PROJECT=global-proj\n", encoding="utf-8")

    repo_dir = Path(str(tmp_path)) / "repo"
    repo_dir.mkdir(parents=True, exist_ok=True)
    (repo_dir / ".env").write_text("ERB_VERTEX_PROJECT=repo-proj\n", encoding="utf-8")

    # Global loaded first
    load_layered_env()
    assert get_env_source("ERB_VERTEX_PROJECT") == "~/.erboard/.env"

    # Untrusted repo does not override global
    load_layered_env(target_repo=repo_dir)
    assert get_env_source("ERB_VERTEX_PROJECT") == "~/.erboard/.env"

    # Trusted repo overrides global
    load_layered_env(target_repo=repo_dir, trust_repo_env=True)
    assert get_env_source("ERB_VERTEX_PROJECT") == "<repo>/.env"

    # Explicit process env overrides repo
    monkeypatch.setenv("ERB_VERTEX_PROJECT", "process-proj")
    state = resolve_vertex_auth()
    assert state.project == "process-proj"
    assert state.project_source == "ERB_VERTEX_PROJECT"

    # Flag overrides process env
    state_flag = resolve_vertex_auth(vertex_project="flag-proj")
    assert state_flag.project == "flag-proj"
    assert state_flag.project_source == "--vertex-project"


# Test 7: gcloud missing / timeout / non-zero exit => hint is None; ADC raising => False
def test_gcloud_and_adc_diagnostics_resilience(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. gcloud missing
    with patch("shutil.which", return_value=None):
        state = resolve_vertex_auth()
        assert state.gcloud_installed is False
        assert state.gcloud_project_hint is None

    # 2. gcloud timeout
    with patch("shutil.which", return_value="/usr/bin/gcloud"):
        with patch(
            "subprocess.run",
            side_effect=subprocess.TimeoutExpired(cmd="gcloud", timeout=3),
        ):
            state = resolve_vertex_auth()
            assert state.gcloud_installed is True
            assert state.gcloud_project_hint is None

    # 3. gcloud non-zero returncode
    mock_proc = Mock(returncode=1, stdout="", stderr="error")
    with patch("shutil.which", return_value="/usr/bin/gcloud"):
        with patch("subprocess.run", return_value=mock_proc):
            state = resolve_vertex_auth()
            assert state.gcloud_project_hint is None

    # 4. ADC raising
    with patch("google.auth.default", side_effect=Exception("No ADC")):
        state = resolve_vertex_auth()
        assert state.adc_available is False


# Test 8: explain_vertex_error with 403 issue dict and plain string
def test_explain_vertex_error_issue_403_and_variants() -> None:
    # 1. Exact 403 as an exception with .details
    mock_exc = Exception("403 PERMISSION_DENIED")
    mock_exc.code = 403
    mock_exc.status = "PERMISSION_DENIED"
    mock_exc.details = {
        "error": {
            "code": 403,
            "message": (
                "Agent Platform API has not been used in project 815317184322 "
                "before or it is disabled."
            ),
            "status": "PERMISSION_DENIED",
            "details": [
                {
                    "@type": "type.googleapis.com/google.rpc.ErrorInfo",
                    "reason": "SERVICE_DISABLED",
                    "domain": "googleapis.com",
                    "metadata": {
                        "service": "aiplatform.googleapis.com",
                        "consumer": "projects/815317184322",
                        "activationUrl": "https://console.developers.google.com/apis/api/aiplatform.googleapis.com/overview?project=815317184322",
                    },
                }
            ],
        }
    }

    state = VertexAuthState(
        mode="express_key",
        project=None,
        project_source=None,
        location="global",
        location_source=None,
        key_source="ERB_VERTEX_API_KEY",
        ignored_gemini_key=False,
        adc_available=False,
        gcloud_installed=True,
        gcloud_project_hint="hint-proj",
    )

    exp = explain_vertex_error(mock_exc, state)
    assert exp is not None
    assert exp.error_type == "service_disabled"
    assert exp.consumer == "815317184322"
    assert exp.reason == "SERVICE_DISABLED"
    rendered = exp.render(state=state)
    assert "gcloud services enable aiplatform.googleapis.com --project 815317184322" in rendered

    # 2. Plain string
    raw_str = (
        "403 PERMISSION_DENIED ... Agent Platform API has not been used in project 815317184322 "
        "before or it is disabled ... reason SERVICE_DISABLED, service aiplatform.googleapis.com, "
        "activationUrl https://console.developers.google.com/apis/api/aiplatform.googleapis.com/overview?project=815317184322"
    )
    exp_str = explain_vertex_error(raw_str, state)
    assert exp_str is not None
    assert exp_str.consumer == "815317184322"
    assert exp_str.reason == "SERVICE_DISABLED"
    rendered_str = exp_str.render(state=state)
    assert "gcloud services enable aiplatform.googleapis.com --project 815317184322" in rendered_str

    # 3. API_KEY_SERVICE_BLOCKED
    exp_blocked = explain_vertex_error("403 API_KEY_SERVICE_BLOCKED", state)
    assert exp_blocked is not None
    assert exp_blocked.error_type == "api_key_service_blocked"

    # 4. 404 Model or location not found
    exp_404 = explain_vertex_error(
        "404 Model gemini-3.5-flash-lite not found in location global",
        state,
    )
    assert exp_404 is not None
    assert exp_404.error_type == "model_or_location_not_found"

    # 5. Unrelated error returns None
    assert explain_vertex_error("Network is unreachable") is None


# Test 9: Key masking never leaks full keys
def test_key_masking_never_leaks_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ERB_VERTEX_PROJECT", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.delenv("ERB_VERTEX_API_KEY", raising=False)
    full_express_key = "AQ.SuperSecretExpressToken1234abcd"
    full_gemini_key = "AIzaSySecretGeminiToken5678wxyz"

    express_masked = mask_key(full_express_key)
    assert express_masked == "AQ.…abcd"
    assert "SuperSecret" not in express_masked

    gemini_masked = mask_key(full_gemini_key)
    assert gemini_masked == "…wxyz"
    assert "SecretGemini" not in gemini_masked

    # In auth line (no raw key or masked key fragment)
    line = format_auth_line(
        "vertex-ai",
        config=LLMConfig(provider="vertex-ai", api_key=full_express_key),
    )
    assert line == "Auth: Vertex AI · Express key configured via --api-key"
    assert "AQ.…abcd" not in line
    assert full_express_key not in line


# Test 10: Circuit breaker cancels pending agents on SERVICE_DISABLED; 429 retries
def test_circuit_breaker_cancels_pending_agents(monkeypatch: pytest.MonkeyPatch) -> None:
    from erboard.agents.runner import AgentRunner
    from erboard.core.agent import Agent, AgentContext, AgentResult

    # Mock 13 agents
    agents: list[Agent] = []
    call_counts: dict[str, int] = {}

    for i in range(13):
        name = f"agent-{i + 1}"
        call_counts[name] = 0

        class MockAgent(Agent):
            def __init__(self, agent_name: str) -> None:
                self.name = agent_name

            def should_run(self, context: AgentContext) -> bool:
                return True

            def run(self, context: AgentContext) -> AgentResult:
                call_counts[self.name] += 1
                raise Exception("403 PERMISSION_DENIED ... SERVICE_DISABLED")

        agents.append(MockAgent(name))

    runner = AgentRunner(
        agents=agents,
        llm=None,
        provider="vertex-ai",
        model="gemini-3.5-flash-lite",
    )

    with pytest.raises(AuthCircuitBreakerError):
        runner.run_review(".")

    # Exactly 1 agent called; remaining 12 cancelled
    assert call_counts["agent-1"] == 1
    for i in range(1, 13):
        assert call_counts[f"agent-{i + 1}"] == 0

    # 429 is recognized as retryable (does NOT trigger is_non_retryable_auth_error)
    assert is_non_retryable_auth_error(Exception("429 RESOURCE_EXHAUSTED")) is False


# Test 11: _format_gemini_error omits --vertex-ai hint when Vertex
def test_format_gemini_error_omits_hint_when_vertex() -> None:
    exc = Exception("403 API_KEY_SERVICE_BLOCKED")
    err_vertex = _format_gemini_error(exc, is_vertex=True)
    assert "--vertex-ai" not in err_vertex

    err_gemini = _format_gemini_error(exc, is_vertex=False)
    assert "--vertex-ai" in err_gemini


# Test 12: No TTY prompt under CI / non-TTY / PYTEST_CURRENT_TEST
def test_no_tty_prompt_under_ci_or_non_interactive(monkeypatch: pytest.MonkeyPatch) -> None:
    config = LLMConfig(provider="gemini", model="gemini-test")
    # PYTEST_CURRENT_TEST is currently set
    with patch("typer.prompt") as mock_prompt:
        res = prompt_and_save_api_key(config)
        assert res.api_key is None
        mock_prompt.assert_not_called()


# Test 13: Auth line per provider variant
def test_auth_line_variants(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. Vertex AI ADC
    monkeypatch.setenv("ERB_VERTEX_PROJECT", "my-proj")
    monkeypatch.setenv("ERB_VERTEX_LOCATION", "global")
    line_adc = format_auth_line("vertex-ai")
    assert "my-proj" not in line_adc
    assert "ADC project configured via ERB_VERTEX_PROJECT @ global" in line_adc
    assert "--vertex-project" not in line_adc
    assert "--vertex-location" not in line_adc

    # 2. Vertex AI Express key
    monkeypatch.delenv("ERB_VERTEX_PROJECT", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.setenv("ERB_VERTEX_API_KEY", "AQ.test1234abcd")
    line_exp = format_auth_line("vertex-ai")
    assert line_exp == "Auth: Vertex AI · Express key configured via ERB_VERTEX_API_KEY"
    assert "AQ.…" not in line_exp

    # 3. Gemini
    monkeypatch.setenv("ERB_GEMINI_API_KEY", "AIzaSy1234abcd")
    line_gem = format_auth_line("gemini")
    assert line_gem == "Auth: Gemini · API key configured via ERB_GEMINI_API_KEY"
    assert "…abcd" not in line_gem

    # 4. OpenRouter
    monkeypatch.setenv("ERB_OPENROUTER_API_KEY", "sk-or-v1-5678abcd")
    line_or = format_auth_line("openrouter")
    assert line_or == "Auth: OpenRouter · API key configured via ERB_OPENROUTER_API_KEY"
    assert "…abcd" not in line_or
    line_or_zdr = format_auth_line("openrouter", zdr=True)
    assert (
        line_or_zdr
        == "Auth: OpenRouter (ZDR enforced) · API key configured via ERB_OPENROUTER_API_KEY"
    )
    assert "…abcd" not in line_or_zdr

    # 5. Ollama
    line_ollama = format_auth_line("ollama")
    assert line_ollama == "Auth: Ollama · local (no credential)"


# Test 14: Assert no network/API call occurs in the none path
def test_no_network_call_in_none_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ERB_VERTEX_PROJECT", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.delenv("ERB_VERTEX_API_KEY", raising=False)
    monkeypatch.delenv("ERB_GEMINI_API_KEY", raising=False)

    def guard_socket(*args: object, **kwargs: object) -> object:
        raise AssertionError("Network socket opened during unconfigured auth check!")

    with patch("socket.socket", side_effect=guard_socket):
        state = resolve_vertex_auth()
        assert state.mode == "none"


# Test 15: is_ollama_cloud_model helper
def test_is_ollama_cloud_model_classification() -> None:
    from erboard.llm.vertex_diagnostics import is_ollama_cloud_model

    assert is_ollama_cloud_model("nemotron-3-super:cloud") is True
    assert is_ollama_cloud_model("gemma4:31b-cloud") is True
    assert is_ollama_cloud_model("qwen3-coder:480b-cloud") is True
    assert is_ollama_cloud_model("gpt-oss:120b") is False
    assert is_ollama_cloud_model("qwen2.5-coder:7b") is False
    assert is_ollama_cloud_model("") is False
    assert is_ollama_cloud_model(None) is False


# Test 16: format_auth_line differentiates Ollama cloud vs local
def test_format_auth_line_ollama_cloud_vs_local(monkeypatch: pytest.MonkeyPatch) -> None:
    # Local model
    line_local = format_auth_line("ollama", model="gpt-oss:120b")
    assert line_local == "Auth: Ollama · local (no credential)"

    line_local2 = format_auth_line("ollama", model="qwen2.5-coder:7b")
    assert line_local2 == "Auth: Ollama · local (no credential)"

    # Cloud model
    line_cloud = format_auth_line("ollama", model="nemotron-3-super:cloud")
    assert line_cloud == "Auth: Ollama · cloud session (via ollama signin)"

    line_cloud2 = format_auth_line("ollama", model="gemma4:31b-cloud")
    assert line_cloud2 == "Auth: Ollama · cloud session (via ollama signin)"

    # Cloud model with explicit API key
    monkeypatch.setenv("OLLAMA_API_KEY", "ollama_key_1234abcd")
    line_keyed = format_auth_line("ollama", model="nemotron-3-super:cloud")
    assert line_keyed == "Auth: Ollama · API key configured via OLLAMA_API_KEY"
    assert "…abcd" not in line_keyed


# Test 17: explain_vertex_error and is_non_retryable_auth_error ignore Ollama/OpenRouter
def test_vertex_diagnostics_never_claim_ollama_or_openrouter_errors() -> None:
    assert explain_vertex_error("Ollama request failed: 404 model not found") is None
    assert explain_vertex_error("OpenRouter request failed: 401 unauthorized") is None
    assert (
        is_non_retryable_auth_error(Exception("Ollama request failed: 404 model not found"))
        is False
    )
    assert is_non_retryable_auth_error(Exception("OpenRouter 401 unauthorized")) is False


def test_vertex_auth_line_dotenv_source_and_privacy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify .env source attribution avoids claiming CLI flags and hides raw project IDs."""
    erb_home = tmp_path / "home"
    monkeypatch.setenv("ERB_HOME", str(erb_home))
    monkeypatch.delenv("ERB_VERTEX_PROJECT", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.delenv("ERB_VERTEX_LOCATION", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_LOCATION", raising=False)
    monkeypatch.delenv("ERB_VERTEX_API_KEY", raising=False)

    global_env = erb_home / ".erboard" / ".env"
    global_env.parent.mkdir(parents=True, exist_ok=True)
    global_env.write_text(
        "ERB_VERTEX_PROJECT=my-secret-proj-123\nERB_VERTEX_LOCATION=us-central1\n",
        encoding="utf-8",
    )
    load_layered_env()

    config = LLMConfig(
        provider=LLMProviderName.VERTEX_AI,
        vertex_project="my-secret-proj-123",
        vertex_location="us-central1",
    )
    state = resolve_vertex_auth(config, project_from_cli=False, location_from_cli=False)
    assert state.project_source == "~/.erboard/.env"
    assert state.location_source == "~/.erboard/.env"

    line = format_auth_line(
        "vertex-ai",
        config=config,
        project_from_cli=False,
        location_from_cli=False,
    )
    assert "my-secret-proj-123" not in line
    assert line == "Auth: Vertex AI · ADC project configured in ~/.erboard/.env @ us-central1"
    assert "--vertex-project" not in line
    assert "--vertex-location" not in line

    # Explicit --vertex-location flag is noted when passed from CLI
    line_loc_cli = format_auth_line(
        "vertex-ai",
        config=config,
        project_from_cli=False,
        location_from_cli=True,
    )
    assert "my-secret-proj-123" not in line_loc_cli
    assert "location from --vertex-location" in line_loc_cli
    assert "--vertex-project" not in line_loc_cli

    # Conflict suffix preserved when Express API key is also present
    monkeypatch.setenv("ERB_VERTEX_API_KEY", "AQ.conflict1234abcd")
    line_conflict = format_auth_line(
        "vertex-ai",
        config=config,
        project_from_cli=False,
        location_from_cli=False,
    )
    assert "my-secret-proj-123" not in line_conflict
    assert "ADC project configured in ~/.erboard/.env @ us-central1 · API key ignored" in (
        line_conflict
    )


def test_explain_vertex_error_billing_gate_vs_genuine_iam() -> None:
    """Distinguish billing/region-eligibility 403 from genuine missing IAM role 403."""
    billing_msg = (
        "403 PERMISSION_DENIED: Access requires an eligible paid billing account "
        "in a supported region, subject to our terms and policies."
    )
    billing_exc = Exception(billing_msg)
    billing_exp = explain_vertex_error(billing_exc)
    assert billing_exp is not None
    assert billing_exp.error_type == "billing_or_region_restricted"
    assert is_non_retryable_auth_error(billing_exc) is True

    rendered_billing = billing_exp.render()
    assert "billing or region eligibility" in rendered_billing
    assert "eligible paid billing account" in rendered_billing
    assert "--gemini" in rendered_billing
    assert "gemini-4-hydrogen" in rendered_billing
    assert "add-iam-policy-binding" not in rendered_billing
    assert "missing IAM role" not in rendered_billing

    # Genuine IAM 403 still produces roles/aiplatform.user guidance
    iam_exc = Exception(
        "403 PERMISSION_DENIED: Permission 'aiplatform.endpoints.predict' denied "
        "on resource //aiplatform.googleapis.com/projects/demo-proj"
    )
    iam_exp = explain_vertex_error(iam_exc)
    assert iam_exp is not None
    assert iam_exp.error_type == "permission_denied_iam"
    rendered_iam = iam_exp.render()
    assert "roles/aiplatform.user" in rendered_iam
    assert "add-iam-policy-binding" in rendered_iam


def test_format_auth_line_dotenv_and_error_panels_redact_credentials(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify .env Auth lines and provider error panels omit raw project IDs and key fragments."""
    from erboard.llm.vertex_diagnostics import (
        check_gemini_fatal_error,
        check_openrouter_fatal_error,
    )

    erb_home = tmp_path / "home"
    monkeypatch.setenv("ERB_HOME", str(erb_home))
    for var in (
        "ERB_GEMINI_API_KEY",
        "ERB_OPENROUTER_API_KEY",
        "ERB_VERTEX_API_KEY",
        "OLLAMA_API_KEY",
        "ERB_OLLAMA_API_KEY",
        "ERB_VERTEX_PROJECT",
        "GOOGLE_CLOUD_PROJECT",
    ):
        monkeypatch.delenv(var, raising=False)

    env_file = erb_home / ".erboard" / ".env"
    env_file.parent.mkdir(parents=True, exist_ok=True)
    env_file.write_text(
        "\n".join(
            [
                "ERB_GEMINI_API_KEY=AIzaSyDotEnvSecret1111",
                "ERB_OPENROUTER_API_KEY=sk-or-v1-DotEnvSecret2222",
                "ERB_VERTEX_API_KEY=AQ.DotEnvSecret3333",
                "OLLAMA_API_KEY=ollama_dotenv_4444",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    load_layered_env()

    gem_line = format_auth_line("gemini")
    assert gem_line == "Auth: Gemini · API key configured in ~/.erboard/.env"
    assert "…1111" not in gem_line

    # Programmatic override differing from env var uses --api-key
    gem_override = format_auth_line("gemini", api_key="AIzaSyOverride9999")
    assert gem_override == "Auth: Gemini · API key configured via --api-key"
    assert "…9999" not in gem_override

    or_line = format_auth_line("openrouter", zdr=True)
    assert or_line == "Auth: OpenRouter (ZDR enforced) · API key configured in ~/.erboard/.env"
    assert "…2222" not in or_line

    vx_line = format_auth_line("vertex-ai")
    assert vx_line == "Auth: Vertex AI · Express key configured in ~/.erboard/.env"
    assert "AQ.…3333" not in vx_line

    ol_line = format_auth_line("ollama")
    assert ol_line == "Auth: Ollama · API key configured in ~/.erboard/.env"
    assert "…4444" not in ol_line

    # Vertex error panel Using: line omits raw project ID and masked key fragments
    billing_exc = Exception(
        "403 PERMISSION_DENIED: Access requires an eligible paid billing account "
        "in a supported region."
    )
    billing_exp = explain_vertex_error(billing_exc)
    assert billing_exp is not None
    adc_state = VertexAuthState(
        mode="adc_project",
        project="my-secret-proj-123",
        project_source="~/.erboard/.env",
        location="global",
        location_source="default",
        key_source=None,
        ignored_gemini_key=False,
        adc_available=True,
        gcloud_installed=True,
        gcloud_project_hint=None,
    )
    adc_panel = billing_exp.render(state=adc_state)
    assert "Using: ADC project configured in ~/.erboard/.env @ global" in adc_panel
    assert "my-secret-proj-123" not in adc_panel

    express_state = VertexAuthState(
        mode="express_key",
        project=None,
        project_source=None,
        location="global",
        location_source="default",
        key_source="~/.erboard/.env",
        ignored_gemini_key=False,
        adc_available=False,
        gcloud_installed=False,
        gcloud_project_hint=None,
    )
    key_exp = explain_vertex_error("403 API_KEY_SERVICE_BLOCKED", state=express_state)
    assert key_exp is not None
    express_panel = key_exp.render(state=express_state)
    assert "Using: Express API key configured in ~/.erboard/.env" in express_panel
    assert "AQ.…3333" not in express_panel

    # Gemini and OpenRouter fatal error Using: lines omit masked key fragments
    is_fatal_gem, _, gem_body = check_gemini_fatal_error(
        Exception("401 API_KEY_INVALID"), model="gemini-3.5-flash-lite"
    )
    assert is_fatal_gem is True
    assert "Using: Gemini API key configured in ~/.erboard/.env" in gem_body
    assert "…1111" not in gem_body

    is_fatal_or, _, or_body = check_openrouter_fatal_error(
        Exception("401 invalid api key"), model="anthropic/claude-3.5-sonnet"
    )
    assert is_fatal_or is True
    assert "Using: OpenRouter API key configured in ~/.erboard/.env" in or_body
    assert "…2222" not in or_body
