import os

from dotenv import load_dotenv
from pydantic import BaseModel, Field

load_dotenv()


class LLMConfig(BaseModel):
    provider: str = "gemini"
    model: str = "gemini-2.5-flash"
    gemini_api_key: str | None = None

    temperature: float = Field(
        default=0.0,
        ge=0.0,
        le=2.0,
    )

    max_output_tokens: int | None = Field(
        default=None,
        gt=0,
    )

    @classmethod
    def from_environment(cls) -> "LLMConfig":
        return cls(
            provider=os.getenv(
                "ERB_LLM_PROVIDER",
                "gemini",
            ),
            model=os.getenv(
                "ERB_LLM_MODEL",
                "gemini-3.1-flash",
            ),
            gemini_api_key=os.getenv(
                "ERB_GEMINI_API_KEY",
            ),
        )
