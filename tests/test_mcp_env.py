"""Tests for restricted MCP subprocess environments (no external calls)."""

from typing import Any

import pytest

from travel_agent.agents import destination, transport
from travel_agent.config import Settings
from travel_agent.graph import nodes
from travel_agent.mcp_servers.env import server_env


def _settings(**overrides: Any) -> Settings:
    return Settings(_env_file=None, **overrides)


def test_server_env_drops_unrelated_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgres://secret")
    monkeypatch.setenv("APP_ACCESS_TOKEN_SECRET", "jwt-secret")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-secret")
    monkeypatch.setenv("OPEN_ROUTER_API_KEY", "openrouter-secret")
    monkeypatch.setenv("PATH", "/usr/local/bin")

    env = server_env({"SERPAPI_API_KEY": "serp-key", "PYTHONPATH": "/src"})

    assert env["SERPAPI_API_KEY"] == "serp-key"
    assert env["PYTHONPATH"] == "/src"
    assert env["PATH"] == "/usr/local/bin"
    assert "DATABASE_URL" not in env
    assert "APP_ACCESS_TOKEN_SECRET" not in env
    assert "GEMINI_API_KEY" not in env
    assert "OPEN_ROUTER_API_KEY" not in env


def test_server_env_omits_unset_extras(monkeypatch: pytest.MonkeyPatch) -> None:
    env = server_env({"SERPAPI_API_KEY": None, "GEOAPIFY_API_KEY": ""})

    assert "SERPAPI_API_KEY" not in env
    assert "GEOAPIFY_API_KEY" not in env


def test_server_env_keeps_xdg_but_not_uv_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("UV_CACHE_DIR", "/uv-cache")
    monkeypatch.setenv("XDG_DATA_HOME", "/xdg-data")

    env = server_env()

    # ``UV_*`` can carry a tokenized index URL, so it is not inherited.
    assert "UV_CACHE_DIR" not in env
    assert env["XDG_DATA_HOME"] == "/xdg-data"


def test_transport_mcp_config_isolates_server_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _settings(
        serpapi_api_key="serp-key",
        geoapify_api_key="geo-key",
        database_url="postgres://secret",
        open_router_api_key="openrouter-secret",
    )
    monkeypatch.setattr(transport, "get_settings", lambda: settings)

    servers = transport.build_mcp_config()["mcpServers"]
    search_env = servers["travel-search"]["env"]
    discovery_env = servers["travel-discovery"]["env"]

    assert search_env["SERPAPI_API_KEY"] == "serp-key"
    assert "GEOAPIFY_API_KEY" not in search_env
    assert discovery_env["GEOAPIFY_API_KEY"] == "geo-key"
    assert "SERPAPI_API_KEY" not in discovery_env
    for env in (search_env, discovery_env):
        assert env["PYTHONPATH"].endswith("src")
        assert "DATABASE_URL" not in env
        assert "GEMINI_API_KEY" not in env
        assert "OPEN_ROUTER_API_KEY" not in env


def test_destination_mcp_config_isolates_server_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _settings(
        geoapify_api_key="geo-key",
        infoplaza_api_key="weather-key",
        telegram_bot_token="tg-secret",
        serpapi_api_key="serp-secret",
    )
    monkeypatch.setattr(destination, "get_settings", lambda: settings)

    discovery = destination.build_discovery_mcp_config()["mcpServers"][
        destination.TRAVEL_DISCOVERY_SERVER
    ]["env"]
    conditions = destination.build_conditions_mcp_config()["mcpServers"][
        destination.TRAVEL_CONDITIONS_SERVER
    ]["env"]

    assert discovery["GEOAPIFY_API_KEY"] == "geo-key"
    assert "INFOPLAZA_API_KEY" not in discovery
    assert "TELEGRAM_BOT_TOKEN" not in discovery
    assert "SERPAPI_API_KEY" not in discovery
    # The Infoplaza key reaches only the conditions server.
    assert conditions["INFOPLAZA_API_KEY"] == "weather-key"
    assert "GEOAPIFY_API_KEY" not in conditions
    assert "TELEGRAM_BOT_TOKEN" not in conditions
    assert "SERPAPI_API_KEY" not in conditions


def test_node_mcp_params_isolate_server_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _settings(
        openrouteservice_api_key="ors-key",
        telegram_bot_token="tg-key",
        serpapi_api_key="serp-secret",
    )
    monkeypatch.setattr(nodes, "get_settings", lambda: settings)

    geography = nodes._geography_server_params().env
    notification = nodes._notification_server_params().env

    assert geography["OPENROUTESERVICE_API_KEY"] == "ors-key"
    assert "TELEGRAM_BOT_TOKEN" not in geography
    assert "SERPAPI_API_KEY" not in geography
    assert notification["TELEGRAM_BOT_TOKEN"] == "tg-key"
    assert "OPENROUTESERVICE_API_KEY" not in notification
    assert "SERPAPI_API_KEY" not in notification
