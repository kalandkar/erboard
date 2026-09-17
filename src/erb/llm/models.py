from enum import StrEnum

from pydantic import BaseModel, Field


class LLMProvider(StrEnum):
    GEMINI = "gemini"
    OPENAI = "openai"
    OLLAMA = "ollama"


class LLMMessageRole(StrEnum):
    SYSTEM = "system"
    USER = "user"


class LLMMessage(BaseModel):
    role: LLMMessageRole
    content: str


class LLMRequest(BaseModel):
    messages: list[LLMMessage]

    model: str

    temperature: float = Field(
        default=0.0,
        ge=0.0,
        le=2.0,
    )

    max_output_tokens: int | None = Field(
        default=None,
        gt=0,
    )


class LLMUsage(BaseModel):
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None


class LLMResponse(BaseModel):
    content: str

    model: str

    provider: LLMProvider

    usage: LLMUsage | None = None

    raw_response: object | None = None
