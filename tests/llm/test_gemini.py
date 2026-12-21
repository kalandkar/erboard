from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from erboard.core.agent import AgentResult
from erboard.llm.errors import (
    LLMConfigurationError,
    LLMResponseError,
    StructuredOutputError,
)
from erboard.llm.gemini import GeminiProvider
from erboard.llm.models import (
    LLMMessage,
    LLMMessageRole,
    LLMRequest,
)


def _create_provider(client: Mock) -> GeminiProvider:
    provider = object.__new__(GeminiProvider)
    provider.model = "test-model"
    provider.client = client

    return provider


def test_gemini_requires_api_key() -> None:
    with pytest.raises(
        LLMConfigurationError,
        match="ERB_GEMINI_API_KEY",
    ):
        GeminiProvider(
            api_key=None,
            model="gemini-3.1-flash-lite",
        )


def test_gemini_message_split() -> None:
    request = LLMRequest(
        messages=[
            LLMMessage(
                role=LLMMessageRole.SYSTEM,
                content="You are an engineer.",
            ),
            LLMMessage(
                role=LLMMessageRole.USER,
                content="Analyze this repository.",
            ),
        ],
        model="test-model",
    )

    system, user = GeminiProvider._split_messages(
        request,
    )

    assert system == "You are an engineer."
    assert user == "Analyze this repository."


def test_gemini_requires_user_message() -> None:
    request = LLMRequest(
        messages=[
            LLMMessage(
                role=LLMMessageRole.SYSTEM,
                content="System only.",
            ),
        ],
        model="test-model",
    )

    with pytest.raises(
        LLMResponseError,
        match="at least one user message",
    ):
        GeminiProvider._split_messages(request)


def test_gemini_prepares_response_schema() -> None:
    schema = {
        "type": "object",
        "additionalProperties": True,
        "properties": {
            "data": {
                "type": "object",
                "additionalProperties": True,
            },
        },
    }

    prepared = GeminiProvider._prepare_response_schema(schema)

    assert "additionalProperties" not in prepared
    assert "additionalProperties" not in prepared["properties"]["data"]
    assert schema["additionalProperties"] is True


def test_generate_structured_uses_pydantic_response_schema() -> None:
    client = Mock()
    client.models.generate_content.return_value = SimpleNamespace(
        text='{"summary": "done", "findings": []}',
    )
    provider = _create_provider(client)
    request = LLMRequest(
        messages=[
            LLMMessage(
                role=LLMMessageRole.SYSTEM,
                content="You are an architecture reviewer.",
            ),
            LLMMessage(
                role=LLMMessageRole.USER,
                content="Review this repository.",
            ),
        ],
    )

    result = provider.generate_structured(
        request,
        AgentResult,
    )

    assert result.summary == "done"
    assert result.findings == []

    config = client.models.generate_content.call_args.kwargs["config"]

    assert config.response_mime_type == "application/json"
    assert config.response_schema is AgentResult
    assert config.automatic_function_calling is not None
    assert config.automatic_function_calling.disable is True


def test_generate_structured_rejects_invalid_response() -> None:
    client = Mock()
    client.models.generate_content.return_value = SimpleNamespace(
        text='{"summary": 123, "findings": []}',
    )
    provider = _create_provider(client)
    request = LLMRequest(
        messages=[
            LLMMessage(
                role=LLMMessageRole.USER,
                content="Review this repository.",
            ),
        ],
    )

    with pytest.raises(
        StructuredOutputError,
        match="failed AgentResult validation",
    ):
        provider.generate_structured(
            request,
            AgentResult,
        )


def test_generate_structured_rejects_empty_response() -> None:
    client = Mock()
    client.models.generate_content.return_value = SimpleNamespace(text="")
    provider = _create_provider(client)
    request = LLMRequest(
        messages=[
            LLMMessage(
                role=LLMMessageRole.USER,
                content="Review this repository.",
            ),
        ],
    )

    with pytest.raises(
        StructuredOutputError,
        match="empty structured response",
    ):
        provider.generate_structured(
            request,
            AgentResult,
        )


def test_build_config_disables_gemini_afc() -> None:
    request = LLMRequest(
        messages=[
            LLMMessage(
                role=LLMMessageRole.USER,
                content="Review this repository.",
            ),
        ],
    )
    provider = GeminiProvider(
        api_key="test-key",
        model="test-model",
    )

    config = provider._build_config(
        request,
        response_schema=None,
        system_instruction="Review the repository.",
    )

    assert config.automatic_function_calling is not None
    assert config.automatic_function_calling.disable is True


def test_structured_config_disables_gemini_afc() -> None:
    client = Mock()
    client.models.generate_content.return_value = SimpleNamespace(
        text='{"summary": "done", "findings": []}',
    )
    provider = _create_provider(client)
    request = LLMRequest(
        messages=[
            LLMMessage(
                role=LLMMessageRole.USER,
                content="Review this repository.",
            ),
        ],
    )

    provider.generate_structured(request, AgentResult)

    config = client.models.generate_content.call_args.kwargs["config"]
    assert config.automatic_function_calling is not None
    assert config.automatic_function_calling.disable is True


def test_generate_disables_gemini_afc() -> None:
    client = Mock()
    client.models.generate_content.return_value = SimpleNamespace(
        text="Analysis complete.",
    )
    provider = _create_provider(client)

    provider.generate(user_prompt="Review repository.")

    config = client.models.generate_content.call_args.kwargs["config"]
    assert config.automatic_function_calling is not None
    assert config.automatic_function_calling.disable is True


def test_gemini_self_healing_retry_on_invalid_json() -> None:
    client = Mock()
    resp1 = SimpleNamespace(text="invalid json string")
    resp2 = SimpleNamespace(text='{"summary": "recovered summary", "findings": []}')
    client.models.generate_content.side_effect = [resp1, resp2]

    provider = _create_provider(client)
    provider.debug = True
    emitted: list[str] = []
    provider.debug_sink = emitted.append
    provider.active_agent = "code-quality"

    result = provider.generate_structured(
        user_prompt="Review this repository.",
        response_model=AgentResult,
    )

    assert result.summary == "recovered summary"
    assert client.models.generate_content.call_count == 2
    retry_content = client.models.generate_content.call_args_list[1].kwargs["contents"]
    assert "CRITICAL RETRY INSTRUCTION" in retry_content
    all_debug = "\n".join(emitted)
    assert "⚠ [code-quality] Invalid JSON from LLM (attempt 1/" in all_debug


def test_gemini_vertex_adc_mode_initialization() -> None:
    from unittest.mock import patch

    with patch("google.genai.Client") as mock_client_cls:
        provider = GeminiProvider(
            vertexai=True,
            project="my-gcp-project",
            location="global",
            model="gemini-3.5-flash-lite",
        )
        assert provider.vertexai is True
        assert provider.project == "my-gcp-project"
        assert provider.location == "global"
        assert provider.api_key is None
        mock_client_cls.assert_called_once()
        kwargs = mock_client_cls.call_args.kwargs
        assert kwargs.get("vertexai") is True
        assert kwargs.get("project") == "my-gcp-project"
        assert kwargs.get("location") == "global"
        assert kwargs.get("api_key") is None


def test_gemini_vertex_express_mode_initialization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import patch

    from erboard.llm.errors import LLMProviderError

    monkeypatch.delenv("ERB_VERTEX_PROJECT", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)

    vertex_client = Mock()
    vertex_client.models.generate_content.side_effect = Exception("403 API_KEY_SERVICE_BLOCKED")

    with patch("google.genai.Client", return_value=vertex_client) as mock_client_cls:
        provider = GeminiProvider(
            vertexai=True,
            api_key="any-key",
            model="gemini-3.5-flash-lite",
            max_retries=0,
        )
        assert provider.vertexai is True
        assert provider.api_key == "any-key"
        assert provider.project is None
        assert provider.location is None
        mock_client_cls.assert_called_once()
        kwargs = mock_client_cls.call_args.kwargs
        assert kwargs.get("vertexai") is True
        assert kwargs.get("api_key") == "any-key"
        assert kwargs.get("project") is None
        assert kwargs.get("location") is None

        with pytest.raises(LLMProviderError) as exc_info:
            provider.generate(user_prompt="Hello")

        assert provider.vertexai is True
        mock_client_cls.assert_called_once()
        assert "--vertex-ai" not in str(exc_info.value)


def test_gemini_ai_studio_ignores_key_prefix_and_never_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import patch

    from erboard.llm.errors import LLMProviderError

    monkeypatch.setenv("ERB_VERTEX_PROJECT", "unrelated-vertex-project")
    ai_studio_client = Mock()
    ai_studio_client.models.generate_content.side_effect = Exception("403 API_KEY_SERVICE_BLOCKED")

    with patch("google.genai.Client", return_value=ai_studio_client) as mock_client_cls:
        provider = GeminiProvider(
            api_key="AQ.123-or-any-key",
            vertexai=False,
            model="gemini-3.5-flash-lite",
            max_retries=0,
        )
        assert provider.vertexai is False
        assert provider.project is None
        assert provider.location is None
        assert provider.api_key == "AQ.123-or-any-key"
        mock_client_cls.assert_called_once()
        kwargs = mock_client_cls.call_args.kwargs
        assert "vertexai" not in kwargs
        assert kwargs.get("api_key") == "AQ.123-or-any-key"
        assert kwargs.get("project") is None

        with pytest.raises(LLMProviderError) as exc_info:
            provider.generate(user_prompt="Hello")

        assert provider.vertexai is False
        mock_client_cls.assert_called_once()
        assert "--vertex-ai" in str(exc_info.value)


def test_gemini_vertex_missing_both_project_and_key_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ERB_VERTEX_PROJECT", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.delenv("ERB_VERTEX_API_KEY", raising=False)
    monkeypatch.delenv("ERB_GEMINI_API_KEY", raising=False)

    with pytest.raises(ValueError, match="Vertex AI requires either a GCP project ID"):
        GeminiProvider(
            vertexai=True,
            model="gemini-3.5-flash-lite",
        )


def test_gemini_error_hint_on_service_blocked() -> None:
    from erboard.llm.errors import LLMProviderError

    client = Mock()
    client.models.generate_content.side_effect = Exception("403 API_KEY_SERVICE_BLOCKED")
    provider = _create_provider(client)
    provider.max_retries = 0

    with pytest.raises(LLMProviderError) as exc_info:
        provider.generate(user_prompt="Hello")

    err_msg = str(exc_info.value)
    assert "--vertex-ai" in err_msg
    assert "--gemini" in err_msg


def test_gemini_thinking_level_attaches_thinking_config() -> None:
    from unittest.mock import patch

    from google.genai import types

    client = Mock()
    client.models.generate_content.side_effect = [
        SimpleNamespace(text='{"summary": "done", "findings": []}'),
        SimpleNamespace(text="Analysis complete."),
    ]
    emitted: list[str] = []

    with patch("google.genai.Client", return_value=client):
        provider = GeminiProvider(
            api_key="test-key",
            model="gemini-4-hydrogen",
            thinking_level="MEDIUM",
            debug=True,
            debug_sink=emitted.append,
        )

    assert provider.thinking_level == "medium"

    # Structured-output path
    request = LLMRequest(
        messages=[LLMMessage(role=LLMMessageRole.USER, content="Review repo.")],
    )
    provider.generate_structured(request, AgentResult)
    structured_cfg = client.models.generate_content.call_args_list[0].kwargs["config"]
    assert structured_cfg.thinking_config == types.ThinkingConfig(thinking_level="medium")

    # Plain-text path
    provider.generate(user_prompt="Review repo.")
    text_cfg = client.models.generate_content.call_args_list[1].kwargs["config"]
    assert text_cfg.thinking_config == types.ThinkingConfig(thinking_level="medium")

    # Debug output includes thinking_level
    assert any("thinking_level: medium" in line for line in emitted)


def test_gemini_thinking_level_request_path_and_none_omits_thinking_config() -> None:
    from unittest.mock import patch

    from google.genai import types

    client = Mock()
    client.models.generate_content.return_value = SimpleNamespace(
        text="Analysis complete.",
    )
    request = LLMRequest(
        messages=[LLMMessage(role=LLMMessageRole.USER, content="Review repo.")],
    )

    with patch("google.genai.Client", return_value=client):
        provider_none = GeminiProvider(
            api_key="test-key",
            model="gemini-3.5-flash-lite",
            thinking_level=None,
        )
        provider_set = GeminiProvider(
            api_key="test-key",
            model="gemini-4-neon",
            thinking_level="low",
        )

    assert provider_none.thinking_level is None
    none_cfg = provider_none._build_config(request, response_schema=None, system_instruction=None)
    assert none_cfg.thinking_config is None

    provider_none.generate(user_prompt="Review repo.")
    plain_none_cfg = client.models.generate_content.call_args.kwargs["config"]
    assert plain_none_cfg.thinking_config is None

    client.models.generate_content.return_value = SimpleNamespace(
        text='{"summary": "done", "findings": []}',
    )
    provider_none.generate_structured(request, AgentResult)
    struct_none_cfg = client.models.generate_content.call_args.kwargs["config"]
    assert struct_none_cfg.thinking_config is None

    set_cfg = provider_set._build_config(request, response_schema=None, system_instruction=None)
    assert set_cfg.thinking_config == types.ThinkingConfig(thinking_level="low")


def test_gemini_thinking_level_invalid_raises() -> None:
    from erboard.llm.config import ALLOWED_THINKING_LEVELS, LLMConfig, LLMProviderName

    assert ALLOWED_THINKING_LEVELS == ("minimal", "low", "medium", "high", "xhigh")

    with pytest.raises(LLMConfigurationError, match="thinking_level"):
        GeminiProvider(
            api_key="test-key",
            model="gemini-4-hydrogen",
            thinking_level="ultra",
        )

    with pytest.raises(ValueError, match="thinking_level"):
        LLMConfig(
            provider=LLMProviderName.GEMINI,
            model="gemini-4-hydrogen",
            api_key="test-key",
            thinking_level="invalid",
        )

    # Empty string normalizes to None; uppercase normalizes to lowercase.
    cfg_empty = LLMConfig(
        provider=LLMProviderName.GEMINI,
        model="gemini-4-hydrogen",
        api_key="test-key",
        thinking_level="   ",
    )
    assert cfg_empty.thinking_level is None

    cfg_upper = LLMConfig(
        provider=LLMProviderName.GEMINI,
        model="gemini-4-hydrogen",
        api_key="test-key",
        thinking_level="XHIGH",
    )
    assert cfg_upper.thinking_level == "xhigh"


def test_gemini_client_error_400_and_404_fail_fast_without_retry() -> None:
    from google.genai import errors as genai_errors

    from erboard.llm.errors import LLMProviderError

    err_400 = genai_errors.ClientError(
        400,
        {
            "error": {
                "code": 400,
                "message": "Thinking level unsupported",
                "status": "INVALID_ARGUMENT",
            }
        },
    )
    err_404 = genai_errors.ClientError(
        404,
        {"error": {"code": 404, "message": "Model not found", "status": "NOT_FOUND"}},
    )

    for err in (err_400, err_404):
        client = Mock()
        client.models.generate_content.side_effect = err
        provider = _create_provider(client)
        provider.max_retries = 3

        with pytest.raises(LLMProviderError):
            provider.generate(user_prompt="Review repository.")
        assert client.models.generate_content.call_count == 1

        client.models.generate_content.reset_mock()
        with pytest.raises(LLMProviderError):
            provider.generate_structured(
                user_prompt="Review repository.",
                response_model=AgentResult,
            )
        assert client.models.generate_content.call_count == 1


def test_gemini_thinking_level_xhigh_suppresses_sdk_user_warning() -> None:
    import warnings
    from unittest.mock import patch

    client = Mock()
    client.models.generate_content.return_value = SimpleNamespace(text="Done.")

    with patch("google.genai.Client", return_value=client):
        provider = GeminiProvider(
            api_key="test-key",
            model="gemini-4-hydrogen",
            thinking_level="xhigh",
        )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        provider.generate(user_prompt="Review repository.")

    thinking_warnings = [
        w
        for w in caught
        if issubclass(w.category, UserWarning) and "is not a valid ThinkingLevel" in str(w.message)
    ]
    assert thinking_warnings == []
