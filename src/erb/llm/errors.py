class LLMError(Exception):
    """Base exception for LLM failures."""


class LLMConfigurationError(LLMError, ValueError):
    """Raised when LLM configuration is invalid."""


class LLMProviderError(LLMError):
    """Raised when an LLM provider fails."""


class LLMResponseError(LLMError):
    """Raised when an LLM returns an unusable response."""


class StructuredOutputError(RuntimeError):
    """Raised when an LLM response cannot be validated as structured output."""
