"""FastAPI application entrypoint for the Travel Planning Agent."""

from fastapi import FastAPI

from travel_agent.api.routes import router as trips_router
from travel_agent.config import get_settings

settings = get_settings()

app = FastAPI(title=settings.app_name, version=settings.app_version)

app.include_router(trips_router)


@app.get("/health")
async def health() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok"}
