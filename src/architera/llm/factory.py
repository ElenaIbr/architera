"""Factory for configurable language model clients."""

from langchain.chat_models import init_chat_model
from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import SecretStr, ValidationError

from architera.llm.config import LLMSettings


class LLMConfigurationError(ValueError):
    """Configuration problem with a safe, user-facing message."""


def resolve_api_key(settings: LLMSettings) -> SecretStr:
    """Resolve the API key for the configured model provider."""
    credentials = {
        "google_genai": settings.google_api_key,
        "openai": settings.openai_api_key,
        "anthropic": settings.anthropic_api_key,
    }

    provider = settings.llm_provider

    if provider not in credentials:
        raise LLMConfigurationError(
            "Set LLM_PROVIDER to google_genai, openai or anthropic and choose a matching LLM_MODEL."
        )

    api_key = credentials[provider]

    if api_key is None or not api_key.get_secret_value().strip():
        key_name = "GOOGLE_API_KEY" if provider == "google_genai" else f"{provider.upper()}_API_KEY"
        raise LLMConfigurationError(f"Set {key_name} for provider {provider}.")

    return api_key


def create_llm(
    settings: LLMSettings | None = None,
) -> BaseChatModel:
    """Create a language model client using runtime configuration."""
    if settings is None:
        try:
            settings = LLMSettings()
        except ValidationError as error:
            fields = ", ".join(sorted({str(item["loc"][0]).upper() for item in error.errors()}))
            raise LLMConfigurationError(f"Check the configured values for {fields}.") from None

    api_key = resolve_api_key(settings)

    if not settings.llm_model.strip():
        raise LLMConfigurationError("Set LLM_MODEL to a nonempty model identifier.")

    try:
        return init_chat_model(
            model=settings.llm_model,
            model_provider=settings.llm_provider,
            api_key=api_key.get_secret_value(),
            temperature=settings.llm_temperature,
            timeout=settings.llm_timeout,
            max_retries=settings.llm_max_retries,
        )
    except ValueError:
        # Provider validation errors can include the supplied credentials.
        raise LLMConfigurationError(
            "Check LLM_PROVIDER, LLM_MODEL and the configured provider credentials."
        ) from None
