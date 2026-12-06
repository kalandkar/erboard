from erboard.llm.config import LLMProviderName

DEFAULT_MODELS: dict[LLMProviderName, str] = {
    LLMProviderName.GEMINI: "gemini-3.5-flash-lite",
    LLMProviderName.VERTEX_AI: "gemini-3.5-flash-lite",
    LLMProviderName.OPENROUTER: "cohere/north-mini-code:free",
    LLMProviderName.OLLAMA: "qwen3.5:9b",
}

DEFAULT_BASE_URLS: dict[LLMProviderName, str | None] = {
    LLMProviderName.GEMINI: None,
    LLMProviderName.VERTEX_AI: None,
    LLMProviderName.OPENROUTER: "https://openrouter.ai/api/v1",
    LLMProviderName.OLLAMA: "http://localhost:11434",
}

DEFAULT_TIMEOUT_SECONDS: dict[LLMProviderName, float] = {
    LLMProviderName.GEMINI: 60.0,
    LLMProviderName.VERTEX_AI: 60.0,
    LLMProviderName.OPENROUTER: 60.0,
    LLMProviderName.OLLAMA: 300.0,
}

DEFAULT_MAX_RETRIES: int = 2
