"""Tests for application configuration."""

from travel_agent.config import Settings


def test_settings_defaults() -> None:
    settings = Settings(_env_file=None)

    assert settings.app_name == "AI Travel Planner"
    assert settings.app_env == "development"
    assert settings.log_level == "INFO"
    assert settings.openai_api_key is None


def test_settings_reads_environment(monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("INFOPLAZA_API_KEY", "weather-key")

    settings = Settings(_env_file=None)

    assert settings.app_env == "test"
    assert settings.log_level == "DEBUG"
    assert settings.openai_api_key == "test-key"
    assert settings.infoplaza_api_key == "weather-key"
