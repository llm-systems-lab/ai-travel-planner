"""Tests for application configuration."""

import pytest

from travel_agent.config import Settings


def test_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("OPEN_ROUTER_API_KEY", "OPEN_ROUTER_MODEL", "OPEN_ROUTER_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=None)

    assert settings.app_name == "AI Travel Planner"
    assert settings.app_env == "development"
    assert settings.log_level == "INFO"
    assert settings.open_router_api_key is None
    assert settings.open_router_model == "deepseek/deepseek-v4.1-flash"
    assert settings.open_router_base_url == "https://openrouter.ai/api/v1"


def test_settings_reads_environment(monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("OPEN_ROUTER_API_KEY", "test-key")
    monkeypatch.setenv("OPEN_ROUTER_MODEL", "custom/model")
    monkeypatch.setenv("INFOPLAZA_API_KEY", "weather-key")

    settings = Settings(_env_file=None)

    assert settings.app_env == "test"
    assert settings.log_level == "DEBUG"
    assert settings.open_router_api_key == "test-key"
    assert settings.open_router_model == "custom/model"
    assert settings.infoplaza_api_key == "weather-key"
