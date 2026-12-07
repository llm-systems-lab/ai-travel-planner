"""FastAPI application entrypoint for the Travel Planning Agent."""

import logging

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from travel_agent.api.auth import router as auth_router
from travel_agent.api.routes import router as trips_router
from travel_agent.config import get_settings

load_dotenv()

HEALTH_PATH = "/health"


class HealthCheckAccessFilter(logging.Filter):
    """Drop Uvicorn access-log records for the health-check endpoint only.

    Uvicorn emits access records on the ``uvicorn.access`` logger with
    ``record.args`` shaped as ``(client_addr, method, full_path, http_version,
    status_code)``. Only the exact ``/health`` path is dropped; every other path
    (including ``/api/v1/trips`` and ``/docs``) is still logged. Records whose
    arguments do not match that shape are kept.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            path = args[2].split("?", 1)[0]
            return path != HEALTH_PATH
        return True


# Uvicorn configures logging before importing the app, so attaching the filter
# at import time keeps access logging enabled globally while hiding health checks.
logging.getLogger("uvicorn.access").addFilter(HealthCheckAccessFilter())

settings = get_settings()

app = FastAPI(title=settings.app_name, version=settings.app_version)

# Browser access is limited to the origins configured via CORS_ALLOW_ORIGINS
# (local dev by default; set the deployed frontend origin in the environment).
_cors_origins = [
    origin.strip()
    for origin in settings.cors_allow_origins.split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-Client-ID"],
    allow_credentials=False,
)

app.include_router(auth_router)
app.include_router(trips_router)


@app.get(HEALTH_PATH)
async def health() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok"}
