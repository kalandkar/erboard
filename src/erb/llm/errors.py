class LLMError(Exception):
    """Base exception for LLM failures."""


class LLMConfigurationError(LLMError, ValueError):
    """Raised when LLM configuration is invalid."""


class VertexConfigurationError(LLMConfigurationError):
    """Raised when Vertex AI configuration is invalid or missing."""


class LLMProviderError(LLMError):
    """Raised when an LLM provider fails."""


class AuthCircuitBreakerError(LLMError):
    """Raised when the circuit breaker trips on non-retryable auth/config errors."""

    def __init__(self, message: str, explanation: object = None) -> None:
        super().__init__(message)
        self.message = message
        self.explanation = explanation


class LLMResponseError(LLMError):
    """Raised when an LLM returns an unusable response."""


class StructuredOutputError(RuntimeError):
    """Raised when an LLM response cannot be validated as structured output."""

    def __init__(
        self,
        message: str,
        *,
        raw_response: str | None = None,
        validation_error: Exception | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.raw_response = raw_response
        self.validation_error = validation_error

    def format_debug_details(self) -> str:
        """Format detailed validation error and raw response preview for debug diagnostics."""
        parts: list[str] = []
        if self.validation_error is not None:
            parts.append(f"Validation error details:\n{self.validation_error}")
        if self.raw_response is not None:
            preview = (
                self.raw_response[:500] + "... [truncated]"
                if len(self.raw_response) > 500
                else self.raw_response
            )
            parts.append(f"Raw LLM response preview (first 500 chars):\n{preview}")
        return "\n".join(parts)
