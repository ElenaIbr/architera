"""Factory for configurable language model clients."""

from langchain.chat_models import init_chat_model
from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import SecretStr

from architera.llm.config import LLMSettings


def resolve_api_key(settings: LLMSettings) -> SecretStr:
    """Resolve the API key for the configured model provider."""
    credentials = {
        "google_genai": settings.google_api_key,
        "openai": settings.openai_api_key,
        "anthropic": settings.anthropic_api_key,
    }

    provider = settings.llm_provider

    if provider not in credentials:
        raise ValueError(f"Unsupported LLM provider: {provider}")

    api_key = credentials[provider]

    if api_key is None or not api_key.get_secret_value().strip():
        raise ValueError(f"Missing API key for provider: {provider}")

    return api_key


def create_llm(
    settings: LLMSettings | None = None,
) -> BaseChatModel:
    """Create a language model client using runtime configuration."""
    if settings is None:
        settings = LLMSettings()

    api_key = resolve_api_key(settings)

    return init_chat_model(
        model=settings.llm_model,
        model_provider=settings.llm_provider,
        api_key=api_key.get_secret_value(),
        temperature=settings.llm_temperature,
        timeout=settings.llm_timeout,
        max_retries=settings.llm_max_retries,
    )
