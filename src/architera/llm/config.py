"""Configuration for language model providers."""

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class LLMSettings(BaseSettings):
    """Runtime configuration for language model integration."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_provider: str = "google_genai"
    llm_model: str = "gemini-3.1-flash-lite"

    llm_temperature: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
    )

    llm_timeout: float = Field(
        default=60.0,
        gt=0,
    )

    llm_max_retries: int = Field(
        default=2,
        ge=0,
    )

    google_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
