"""Configuration for language model providers."""

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class LLMSettings(BaseSettings):
    """Runtime configuration for language model integration."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
        allow_inf_nan=False,
    )

    llm_provider: str
    llm_model: str

    @field_validator("llm_provider", "llm_model")
    @classmethod
    def required_identifier(cls, value: str) -> str:
        value = value.strip()
        if not value or not value.isprintable():
            raise ValueError("An explicit identifier is required.")
        return value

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

    llm_input_usd_per_million: float | None = Field(default=None, ge=0)
    llm_output_usd_per_million: float | None = Field(default=None, ge=0)

    google_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
