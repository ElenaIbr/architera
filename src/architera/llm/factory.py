"""Explicit provider configuration and synchronous model initialization."""

from langchain.chat_models import init_chat_model
from pydantic import SecretStr, ValidationError

from architera.context.budget import ContextBudget
from architera.llm.config import LLMSettings
from architera.llm.resilience import RetryingModel

PROVIDER_KEYS = {
    "google_genai": "google_api_key",
    "openai": "openai_api_key",
    "anthropic": "anthropic_api_key",
}


class LLMConfigurationError(ValueError):
    """Configuration problem with a safe, user-facing message."""


def resolve_api_key(settings: LLMSettings) -> SecretStr:
    field = PROVIDER_KEYS.get(settings.llm_provider)
    if not field:
        raise LLMConfigurationError("Set LLM_PROVIDER to one of " + ", ".join(PROVIDER_KEYS) + ".")
    key = getattr(settings, field)
    if key is None or not key.get_secret_value().strip():
        raise LLMConfigurationError(f"Set {field.upper()} for provider {settings.llm_provider}.")
    return key


def load_settings() -> LLMSettings:
    """Validate without creating a provider or contacting a repository."""
    try:
        settings = LLMSettings()
    except ValidationError as error:
        fields = ", ".join(sorted({str(item["loc"][0]).upper() for item in error.errors()}))
        raise LLMConfigurationError(
            f"Missing or invalid LLM configuration ({fields}). "
            "Set LLM_PROVIDER and LLM_MODEL in the environment or .env. "
            "Supported providers: " + ", ".join(PROVIDER_KEYS) + "."
        ) from None
    try:
        ContextBudget()
    except ValidationError as error:
        fields = ", ".join("CONTEXT_" + str(item["loc"][0]).upper() for item in error.errors())
        raise LLMConfigurationError(
            f"Invalid context limits ({fields}). Check the environment or .env."
        ) from None
    resolve_api_key(settings)
    return settings


def create_llm(settings: LLMSettings | None = None) -> RetryingModel:
    settings = settings or load_settings()
    key = resolve_api_key(settings)
    try:
        client = init_chat_model(
            model=settings.llm_model,
            model_provider=settings.llm_provider,
            api_key=key.get_secret_value(),
            temperature=settings.llm_temperature,
            timeout=settings.llm_timeout,
            # Google counts attempts. OpenAI and Anthropic count additional retries.
            max_retries=1 if settings.llm_provider == "google_genai" else 0,
        )
    except Exception:
        raise LLMConfigurationError(
            "Check LLM_PROVIDER, LLM_MODEL and the configured provider credentials."
        ) from None
    return RetryingModel(client, settings.llm_max_retries)
