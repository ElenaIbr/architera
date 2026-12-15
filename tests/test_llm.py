"""Offline settings, provider initialization and safe CLI errors."""

from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from architera.cli import app
from architera.llm import factory
from architera.llm.config import LLMSettings


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch):
    monkeypatch.setitem(LLMSettings.model_config, "env_file", None)
    for field in LLMSettings.model_fields:
        monkeypatch.delenv(field.upper(), raising=False)
        monkeypatch.delenv(field, raising=False)
    initializer = Mock()
    monkeypatch.setattr(factory, "init_chat_model", initializer)
    return initializer


def test_defaults_and_environment(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "google_genai")
    monkeypatch.setenv("LLM_MODEL", "gemini-3.1-flash-lite")
    settings = LLMSettings()
    assert settings.llm_provider == "google_genai"
    assert settings.llm_model == "gemini-3.1-flash-lite"
    assert settings.llm_timeout == 60
    assert settings.llm_max_retries == 2
    monkeypatch.setenv("LLM_TIMEOUT", "15")
    assert LLMSettings().llm_timeout == 15


@pytest.mark.parametrize(
    ("provider", "key"),
    [
        ("google_genai", "google_api_key"),
        ("openai", "openai_api_key"),
        ("anthropic", "anthropic_api_key"),
    ],
)
def test_provider_parameters(isolated_settings, provider, key):
    keys = dict(google_api_key="other", openai_api_key="other", anthropic_api_key="other")
    keys[key] = "synthetic-secret"
    settings = LLMSettings(
        llm_provider=provider,
        llm_model="test-model",
        llm_temperature=0.3,
        llm_timeout=30,
        llm_max_retries=1,
        **keys,
    )
    assert factory.resolve_api_key(settings).get_secret_value() == "synthetic-secret"
    assert "synthetic-secret" not in repr(settings)
    assert factory.create_llm(settings).client is isolated_settings.return_value
    isolated_settings.assert_called_once_with(
        model="test-model",
        model_provider=provider,
        temperature=0.3,
        timeout=30,
        max_retries=1 if provider == "google_genai" else 0,
        api_key="synthetic-secret",
    )


@pytest.mark.parametrize(
    ("environment", "hint"),
    [
        ({}, "GOOGLE_API_KEY"),
        ({"LLM_PROVIDER": "openai", "OPENAI_API_KEY": "  "}, "OPENAI_API_KEY"),
        ({"LLM_PROVIDER": "synthetic-secret"}, "LLM_PROVIDER"),
        ({"LLM_TIMEOUT": "synthetic-secret"}, "LLM_TIMEOUT"),
        ({"LLM_TEMPERATURE": "1.5"}, "LLM_TEMPERATURE"),
        ({"LLM_MAX_RETRIES": "-1"}, "LLM_MAX_RETRIES"),
    ],
)
def test_safe_config_error(tmp_path, monkeypatch, isolated_settings, environment, hint):
    monkeypatch.setenv("LLM_PROVIDER", "google_genai")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-secret")
    for field, value in environment.items():
        monkeypatch.setenv(field, value)
    with pytest.raises(factory.LLMConfigurationError) as caught:
        factory.create_llm()
    assert "synthetic-secret" not in str(caught.value)
    output = tmp_path / "reports"
    result = CliRunner().invoke(app, ["run", str(tmp_path), "-o", str(output), "--debug"])
    assert result.exit_code == 1
    assert hint in result.output
    assert "synthetic-secret" not in result.output
    assert not output.exists()
    isolated_settings.assert_not_called()


def test_provider_validation_error_does_not_expose_input(isolated_settings):
    isolated_settings.side_effect = ValueError("invalid input synthetic-secret")
    with pytest.raises(factory.LLMConfigurationError) as caught:
        factory.create_llm(
            LLMSettings(
                llm_provider="google_genai", llm_model="test", google_api_key="synthetic-secret"
            )
        )
    assert "synthetic-secret" not in str(caught.value)
    isolated_settings.assert_called_once()


def test_blank_model_rejected(isolated_settings, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", " ")
    with pytest.raises(factory.LLMConfigurationError, match="LLM_MODEL"):
        factory.create_llm()
    isolated_settings.assert_not_called()


@pytest.mark.parametrize(
    "provider,model",
    [
        (None, None),
        (None, "name"),
        ("openai", None),
        (" ", "name"),
        ("openai", "  "),
        ("unknown", "name"),
    ],
)
def test_fail_before_repository(monkeypatch, isolated_settings, provider, model):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-secret")
    if provider is not None:
        monkeypatch.setenv("LLM_PROVIDER", provider)
    if model is not None:
        monkeypatch.setenv("LLM_MODEL", model)
    resolve = Mock()
    scan = Mock()
    monkeypatch.setattr("architera.cli.resolve_repository", resolve)
    monkeypatch.setattr("architera.cli.scan_repository", scan)
    result = CliRunner().invoke(app, ["run", "https://example.invalid/repo.git"])
    assert result.exit_code == 1 and "LLM_PROVIDER" in result.output
    assert "synthetic-secret" not in result.output
    resolve.assert_not_called()
    scan.assert_not_called()
    isolated_settings.assert_not_called()


def test_dotenv_precedence(tmp_path, monkeypatch, isolated_settings):
    path = tmp_path / "test.env"
    path.write_text("LLM_PROVIDER=openai\nLLM_MODEL=file-model\nOPENAI_API_KEY=synthetic-secret\n")
    monkeypatch.setitem(LLMSettings.model_config, "env_file", path)
    assert factory.load_settings().llm_model == "file-model"
    monkeypatch.setenv("LLM_MODEL", " custom-model ")
    assert factory.load_settings().llm_model == "custom-model"
