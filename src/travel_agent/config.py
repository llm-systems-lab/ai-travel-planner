"""Application configuration loaded from environment variables and `.env`."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

from travel_agent.http_logging import configure_http_logging

# Keep httpx/httpcore request logging quiet project-wide (importing this module
# is the earliest point shared by the app, the agents and the MCP servers).
configure_http_logging()


class Settings(BaseSettings):
    """Runtime settings for the Travel Planning Agent."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "AI Travel Planner"
    app_version: str = "0.1.0"
    app_env: str = "development"
    log_level: str = "INFO"

    # LLM / AI provider API keys
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    google_api_key: str | None = None

    # Gemini agent
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.5-flash-lite"

    # Travel data APIs
    serpapi_api_key: str | None = None
    geoapify_api_key: str | None = None
    openrouteservice_api_key: str | None = None
    infoplaza_api_key: str | None = None
    google_maps_api_key: str | None = None
    amadeus_api_key: str | None = None
    amadeus_api_secret: str | None = None

    # Telegram
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None

    # CORS: comma-separated list of origins allowed to call the API from a
    # browser (local dev by default; add the deployed frontend origin here).
    cors_allow_origins: str = "http://localhost:5173"

    # Shared-password API access. All /api/v1 endpoints except
    # POST /api/v1/auth/access require a Bearer token obtained with the shared
    # password. Never hardcode these; the secret signs the JWT.
    app_access_password: str | None = None
    app_access_token_secret: str | None = None

    # Persistence (Neon PostgreSQL). Accepts a libpq DSN such as
    # ``postgresql://user:pass@host/db?sslmode=require`` (Neon's pooled
    # connection string); it is normalized to the asyncpg driver at runtime.
    # Backend-only: never expose this to the frontend. When unset, trip
    # planning still works but trip history is unavailable.
    database_url: str | None = None


@lru_cache
def get_settings() -> Settings:
    """Return a cached `Settings` instance."""
    return Settings()


settings = get_settings()
