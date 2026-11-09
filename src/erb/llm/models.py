from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class LLMProvider(StrEnum):
    GEMINI = "gemini"
    OPENAI = "openai"
    OLLAMA = "ollama"
    VERTEX_AI = "vertex-ai"

    @classmethod
    def _missing_(cls, value: object) -> LLMProvider | None:
        if isinstance(value, str):
            normalized = value.lower().replace("_", "-")
            if normalized in ("vertex", "vertexai", "vertex-ai"):
                return cls.VERTEX_AI
        return None


class LLMMessageRole(StrEnum):
    SYSTEM = "system"
    USER = "user"


class LLMMessage(BaseModel):
    role: LLMMessageRole
    content: str


class LLMRequest(BaseModel):
    messages: list[LLMMessage]

    model: str | None = None

    temperature: float | None = Field(
        default=None,
        ge=0.0,
        le=2.0,
    )

    max_output_tokens: int | None = Field(
        default=None,
        gt=0,
    )

    response_schema: dict[str, object] | None = None


class LLMUsage(BaseModel):
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None

    def __add__(self, other: LLMUsage | None) -> LLMUsage:
        if other is None:
            return self.model_copy()

        in_tok = None
        if self.input_tokens is not None or other.input_tokens is not None:
            in_tok = (self.input_tokens or 0) + (other.input_tokens or 0)

        out_tok = None
        if self.output_tokens is not None or other.output_tokens is not None:
            out_tok = (self.output_tokens or 0) + (other.output_tokens or 0)

        tot_tok = None
        if self.total_tokens is not None or other.total_tokens is not None:
            tot_tok = (self.total_tokens or 0) + (other.total_tokens or 0)
        elif in_tok is not None or out_tok is not None:
            tot_tok = (in_tok or 0) + (out_tok or 0)

        return LLMUsage(
            input_tokens=in_tok,
            output_tokens=out_tok,
            total_tokens=tot_tok,
        )


class LLMResponse(BaseModel):
    content: str

    model: str

    provider: LLMProvider

    usage: LLMUsage | None = None

    raw_response: object | None = None
