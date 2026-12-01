# AI Travel Planner

[![CI](https://github.com/llm-systems-lab/ai-travel-planner/actions/workflows/ci.yml/badge.svg)](https://github.com/llm-systems-lab/ai-travel-planner/actions/workflows/ci.yml)

An AI-powered travel-planning backend that turns a structured travel request into a
researched, day-by-day travel plan and (optionally) delivers it through Telegram.

Given a request — origin, destination, dates, travellers, interests and pace — the
agent researches flights and hotels, discovers destination places and weather, builds a
multi-day itinerary with walking routes, validates it deterministically, and returns a
`TravelPlan` through a REST API. For requests that include a `telegram_chat_id`, it also
sends the plan to that Telegram chat.

It is built as a multi-agent [LangGraph](https://langchain-ai.github.io/langgraph/)
workflow on top of [Model Context Protocol](https://modelcontextprotocol.io/) (MCP) tool
servers, with Google Gemini as the LLM.

> This is a backend/service project. It researches and presents options; it does **not**
> perform bookings, payments, or purchases. The user follows the provider links to book.
> There is no frontend or chatbot UI — the API is documented through Swagger UI (`/docs`).

## Table of contents

- [Architecture](#architecture)
- [Features](#features)
- [Technology stack](#technology-stack)
- [Architecture detail](#architecture-detail)
- [Project structure](#project-structure)
- [Environment variables and API keys](#environment-variables-and-api-keys)
- [Local installation and startup](#local-installation-and-startup)
- [Using the agent through Swagger (`/docs`)](#using-the-agent-through-swagger-docs)
- [Telegram notifications](#telegram-notifications)
- [Running the workflow directly from Python](#running-the-workflow-directly-from-python)
- [Deploying on Render](#deploying-on-render)
- [Testing and linting](#testing-and-linting)
- [Continuous integration](#continuous-integration)
- [Free-tier limitations](#free-tier-limitations)
- [Current implementation notes and limitations](#current-implementation-notes-and-limitations)

## Architecture

![AI Travel Planner architecture](docs/architecture.svg)

The image above (`docs/architecture.svg`) shows the entrypoints, the LangGraph
orchestrator, the three LLM agents, the five MCP tool servers, and the external
providers.

## Features

Implemented in this repository:

- **Multi-agent orchestration with LangGraph.** A `TravelState` graph runs the Transport
  and Destination agents in parallel, then hotel ranking, the Itinerary Agent,
  finalization, and (conditionally) notification.
- **Three LLM agents** (Transport, Destination, Itinerary) powered by Google Gemini via
  LangChain, each producing validated Pydantic structured output.
- **Five MCP tool servers** over stdio: Travel Search, Travel Discovery, Travel
  Conditions, Travel Geography, and Travel Notification.
- **Deterministic parsing and guardrails around the LLM**, using the actual provider
  responses:
  - `hotels.py` re-parses hotel properties deterministically and ranks them.
  - `flights.py` re-parses the SerpApi flight response into `FlightOption` records.
  - `places.py` re-extracts Geoapify places and merges/deduplicates them.
  - `weather.py` re-parses the Open-Meteo forecast.
  - `itinerary.py` validates the itinerary (times, overlaps, coordinates) with a bounded
    correction loop.
- **Correct round-trip handling.** Only flight options that contain both an outbound and a
  return segment are presented as round trips; outbound-only options are never shown as
  complete round trips.
- **Currency-aware pricing.** The requested currency is forwarded to the hotel search and
  recorded only when the provider confirms it; ambiguous price symbols are never assumed.
  The estimated total is computed only when all prices are in one currency.
- **Airport discovery with a predictable limit.** Nearby international airports are
  discovered by Geoapify and capped at the 10 most relevant IATA codes per location.
- **Coordinate provenance** so GPS points that came from the model (rather than Geoapify)
  are not presented as verified walking routes.
- **Telegram delivery** with message-length splitting.
- **REST API** exposing `POST /api/v1/trips` (returns a `TravelPlan`) and `GET /health`.
- **Optional LangSmith tracing** with a `run_type` classifier (`prod` / `smoke` /
  `pytest`).
- **Safe application-level HTTP logging** (method, endpoint path, status, duration — no
  secrets, no full URLs, no bodies).

## Technology stack

| Technology | Purpose |
|---|---|
| Python 3.13 | Language and runtime (`requires-python = ">=3.13"`) |
| [uv](https://docs.astral.sh/uv/) | Dependency and environment management |
| FastAPI + Uvicorn | REST API and server |
| Pydantic v2 / pydantic-settings | Domain models and configuration |
| LangChain (`langchain[mcp]`) | LLM agents and MCP integration |
| LangGraph | Workflow orchestration |
| langchain-google-genai | Google Gemini LLM provider |
| MCP Python SDK (`mcp`) | MCP servers and client |
| httpx | Async HTTP for external APIs |
| LangSmith (optional) | Tracing |
| pytest / pytest-asyncio | Tests |
| Ruff | Linting and formatting |

## Architecture detail

### Orchestration (LangGraph)

The orchestrator is a LangGraph state machine, not an LLM agent. It executes this flow:

```
START -> initialize -> (transport_agent || destination_agent) -> rank_hotels
      -> itinerary_agent -> finalize_plan -> [ notify_user -> END ] or [ END ]
```

- `initialize` seeds the workflow from the `TravelRequest`.
- `transport_agent` and `destination_agent` run in parallel on the same `TravelState`.
- `rank_hotels` deterministically ranks the parsed hotel options.
- `itinerary_agent` waits for both research branches, then the application backfills
  coordinates, computes walking routes with OpenRouteService, validates the itinerary and
  runs a bounded correction loop.
- `finalize_plan` assembles and validates the `TravelPlan` (or reports that no usable plan
  could be produced).
- `notify_user` delivers the plan via Telegram, but only when a usable plan exists **and**
  the request supplied a `telegram_chat_id`.

Graph definition: `src/travel_agent/graph/builder.py`. Nodes and the deterministic
helpers live in `src/travel_agent/graph/nodes.py`.

### Agents (Google Gemini)

| Agent | Module | Responsibility | Tools |
|---|---|---|---|
| Transport Agent | `agents/transport.py` | Flights and hotels | `travel-discovery_geocode`, `travel-discovery_search_airports`, `travel-search_search_flights`, `travel-search_search_hotels` |
| Destination Agent | `agents/destination.py` | Attractions, restaurants, other places, weather | `geocode`, `search_attractions`, `search_restaurants`, `search_places`, `get_weather_forecast` |
| Itinerary Agent | `agents/itinerary.py` | Day-by-day plan (no external tools) | — |

Each agent returns validated structured output. The raw provider payloads are then
re-parsed deterministically by the application modules listed under
[Features](#features).

### MCP servers

MCP servers expose tools; they are not agents. Agent tool calls go through LangChain's
`MCPAdapter` (`from langchain.mcp import MCPAdapter`), while the orchestrator's own calls
(routing and notification) use the project's async `MCPClient` (`mcp_client/`). All
servers run as separate subprocesses using stdio transport.

| MCP server | Module | Tools | Backed by |
|---|---|---|---|
| Travel Search | `mcp_servers/travel_search/server.py` | `search_flights`, `search_hotels` | SerpApi |
| Travel Discovery | `mcp_servers/travel_discovery/server.py` | `geocode`, `search_airports`, `search_attractions`, `search_restaurants`, `search_places` | Geoapify |
| Travel Conditions | `mcp_servers/travel_conditions/server.py` | `get_weather_forecast` | Open-Meteo |
| Travel Geography | `mcp_servers/travel_geography/server.py` | `get_directions`, `get_distance_matrix` | OpenRouteService |
| Travel Notification | `mcp_servers/travel_notification/server.py` | `send_travel_plan` | Telegram Bot API |

### External integrations

- **Google Gemini** — the LLM for all three agents (model from `GEMINI_MODEL`).
- **SerpApi** — Google Flights and Google Hotels.
- **Geoapify** — geocoding and place search (attractions, restaurants, museums,
  airports). Category identifiers are validated against an explicit allowlist before any
  request is made.
- **OpenRouteService** — walking directions and distance matrices used to validate and
  enrich the itinerary.
- **Open-Meteo** — daily weather forecasts (no API key required).
- **Telegram Bot API** — delivery of the completed plan.
- **LangSmith** — optional tracing.

Provider clients live under `src/travel_agent/integrations/`.

## Project structure

```text
src/travel_agent/
    agents/            transport.py, destination.py, itinerary.py
    api/               routes.py (POST /api/v1/trips)
    graph/             builder.py (workflow), nodes.py (nodes + deterministic helpers)
    integrations/      serpapi/, geoapify/, openrouteservice/, open_meteo/, telegram/
    mcp_client/        client.py  (async stdio MCP client)
    mcp_servers/       travel_search/, travel_discovery/, travel_conditions/,
                       travel_geography/, travel_notification/
    config.py          pydantic-settings configuration
    main.py            FastAPI app (GET /health)
    schemas.py         Pydantic domain models
    state.py           TravelState (LangGraph state)
    flights.py         deterministic flight response parsing
    hotels.py          deterministic hotel parsing and ranking
    places.py          deterministic Geoapify place extraction and merging
    weather.py         deterministic Open-Meteo forecast parsing
    itinerary.py       itinerary validation and finalization
    http_logging.py    safe application-level HTTP logging
tests/                 unit tests (no real external API calls)
scripts/               per-component and end-to-end smoke tests (real API calls)
docs/architecture.svg  architecture diagram
```

## Environment variables and API keys

### Prerequisites

- Python 3.13+ (see `.python-version`)
- [uv](https://docs.astral.sh/uv/)
- API keys for Google Gemini, SerpApi, Geoapify, OpenRouteService, and a Telegram bot
  (Telegram is only needed if you want notifications).

### Configuration

Configuration is loaded from a `.env` file in the project root (the code also reads
process environment variables). Copy `.env.example` and fill in real values:

```bash
cp .env.example .env
```

`.env.example` is the source of truth for the variable names.

| Variable | Required | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | Yes | Google Gemini API key for the agents (`GOOGLE_API_KEY` is also accepted as a fallback) |
| `GEMINI_MODEL` | No | Gemini model name (default: `gemini-3.5-flash-lite`) |
| `SERPAPI_API_KEY` | Yes | SerpApi key for flights and hotels |
| `GEOAPIFY_API_KEY` | Yes | Geoapify key for geocoding, places, and airports |
| `OPENROUTESERVICE_API_KEY` | Yes | OpenRouteService key for directions and distance matrices |
| `TELEGRAM_BOT_TOKEN` | Yes | Telegram bot token (server-side only; never exposed to API callers) |
| `TELEGRAM_CHAT_ID` | No | Default chat ID for server-side/script runs. **Not** used as a fallback for API requests, which must supply `telegram_chat_id` themselves. |
| `LANGSMITH_TRACING` | No | Enables LangSmith tracing (`true`/`false`) |
| `LANGSMITH_API_KEY` | No | LangSmith API key (when tracing) |
| `LANGSMITH_PROJECT` | No | LangSmith project name (when tracing) |
| `TRACING_RUN_TYPE` | No | Classifies the run as `prod`, `smoke` or `pytest` (written only as the `run_type` metadata attribute). Set to `prod` on Render; the smoke scripts force `smoke` and the test suite forces `pytest`. Unset locally attaches nothing; an invalid value raises an error. |

### Where to get the keys

- Google Gemini: <https://aistudio.google.com/app/apikey>
- SerpApi: <https://serpapi.com/manage-api-key>
- Geoapify: <https://myprojects.geoapify.com/>
- OpenRouteService: <https://openrouteservice.org/dev/#/signup>
- Telegram bot: create a bot with [@BotFather](https://t.me/BotFather) to get the token
- LangSmith (optional): <https://smith.langchain.com/>

Never commit your real `.env` file or any secrets. `.env` is git-ignored.

## Local installation and startup

```bash
# Clone and enter the repository
git clone <repository-url>
cd ai-travel-planner

# Install dependencies (creates/updates the virtual environment)
uv sync

# Create your local environment file and fill in the values
cp .env.example .env
```

Start the FastAPI application with Uvicorn:

```bash
uv run uvicorn travel_agent.main:app --reload
```

The app starts on `http://127.0.0.1:8000`.

To run the full end-to-end workflow without the API (this makes real external API calls
and, if a chat ID is configured in the script, may send a Telegram message), use the
workflow smoke test:

```bash
uv run python scripts/travel_workflow_smoke_test.py
```

Component smoke tests are also available under `scripts/` (for example
`transport_agent_smoke_test.py`, `destination_agent_smoke_test.py`,
`itinerary_agent_smoke_test.py`, and per-MCP-server scripts). All smoke scripts make real
API calls and consume provider quota.

## Using the agent through Swagger (`/docs`)

FastAPI serves interactive documentation automatically:

- Swagger UI: `http://127.0.0.1:8000/docs`
- OpenAPI schema: `http://127.0.0.1:8000/openapi.json`

Two routes are available:

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Liveness probe. Returns `{"status": "ok"}`. |
| `POST` | `/api/v1/trips` | Plan a trip from a `TravelRequest` and return a `TravelPlan`. |

### Step by step

1. Start the server (`uv run uvicorn travel_agent.main:app --reload`) and open
   `http://127.0.0.1:8000/docs`.
2. Expand **`POST /api/v1/trips`** and click **Try it out**.
3. Replace the placeholder request body with your own JSON (example below).
4. Click **Execute**. The call runs the entire planning workflow synchronously, so it can
   take tens of seconds to a few minutes.
5. Inspect the **Response body**. `200` returns a `TravelPlan`; see
   [Understanding the response](#understanding-the-response).

Planning is synchronous and long-running: the endpoint performs live flight, hotel,
place, weather, and routing research inside the request.

### Example request

```json
{
  "origin": "Warsaw, Poland",
  "destination": "London, United Kingdom",
  "departure_date": "2026-12-15",
  "return_date": "2026-12-18",
  "adults": 1,
  "currency": "EUR",
  "total_budget": 1500,
  "interests": ["history", "architecture", "museums", "local food"],
  "travel_pace": "moderate",
  "hotel_preferences": ["central"],
  "additional_notes": "Prefer walking where practical.",
  "telegram_chat_id": null
}
```

Field notes:

- `origin` / `destination` must be non-empty and different.
- `return_date` must be later than `departure_date`; trips longer than 90 days are
  rejected.
- `currency` is a three-letter code (`^[A-Z]{3}$`); it defaults to `EUR`.
- `adults` must be at least 1; `children_ages` (optional) must each be between 0 and 17.
- `travel_pace` is one of `relaxed`, `moderate`, `packed`.
- `telegram_chat_id` is optional; omit it (or send `null`) to skip notification.

Equivalent `curl`:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/trips \
  -H "Content-Type: application/json" \
  -d '{
    "origin": "Warsaw, Poland",
    "destination": "London, United Kingdom",
    "departure_date": "2026-12-15",
    "return_date": "2026-12-18",
    "adults": 1,
    "currency": "EUR",
    "interests": ["history", "architecture", "museums", "local food"],
    "travel_pace": "moderate"
  }'
```

### Understanding the response

`200 OK` returns a `TravelPlan` (see `src/travel_agent/schemas.py`). Lists may be empty or
partial depending on what the providers actually returned. An abridged example:

```json
{
  "request": { "...": "the request as submitted" },
  "flight_options": [
    {
      "airline": "Wizz Air",
      "flight_number": "W6 1301",
      "departure_airport": "WAW",
      "arrival_airport": "LTN",
      "departure_at": "2026-12-15T08:00:00",
      "arrival_at": "2026-12-15T10:00:00",
      "duration_minutes": 180,
      "stops": 0,
      "price": "120.00",
      "currency": "EUR",
      "return_flight_number": "W6 1304",
      "return_departure_at": "2026-12-18T18:00:00",
      "return_arrival_at": "2026-12-18T20:00:00"
    }
  ],
  "hotel_options": [
    {
      "name": "Central Hotel",
      "price_total": "540.00",
      "price_per_night": "180.00",
      "currency": "EUR",
      "rating": 4.4,
      "review_count": 1200,
      "hotel_class": 4,
      "check_in_date": "2026-12-15",
      "check_out_date": "2026-12-18"
    }
  ],
  "weather": {
    "latitude": 51.5074,
    "longitude": -0.1278,
    "timezone": "Europe/London",
    "forecast_available": true,
    "days": [ { "date": "2026-12-15", "temperature_2m_max": 9.0 } ]
  },
  "places": [ { "name": "Tower of London", "category": "tourism.attraction" } ],
  "itinerary": [
    {
      "date": "2026-12-15",
      "title": "Arrival",
      "activities": [
        { "time": "14:00", "end_time": "16:00", "name": "Tower of London" }
      ]
    }
  ],
  "estimated_total_cost": "660.00",
  "currency": "EUR",
  "notes": []
}
```

Key points:

- **`flight_options`** — each entry is one option; for round trips the return leg lives on
  the same `FlightOption` via the `return_*` fields. An option is only shown when it is a
  complete round trip (or a valid one-way when that applies).
- **`hotel_options`** — prices carry the currency the provider actually used. If a price
  currency cannot be established reliably, `currency` is `null` rather than guessed.
- **`weather`** — `forecast_available` indicates whether the provider covers the trip
  dates. Far-future trips may have no forecast.
- **`itinerary`** — day-by-day activities; activity coordinates and walking legs are
  filled in only when they could be verified/routed.
- **`estimated_total_cost`** — computed only when **all** flight and hotel prices are in
  the requested currency; a single price in another currency withholds the total, which is
  then `null` and `notes` explains why.
  (for example mismatched currencies, with no conversion applied).
- **`notes`** — human-readable caveats such as missing return flights, unverified
  coordinates, unrouted legs, or unavailable weather.

### Error responses

```json
{ "detail": "Travel planning failed. Please try again later." }
```

- `422 Unprocessable Entity` — the request body failed validation (missing field,
  `return_date` not later than `departure_date`, trip longer than 90 days, and so on).
- `502 Bad Gateway` — the workflow raised an error or produced no usable plan. Internal
  details are not exposed.

## Telegram notifications

- The recipient comes from the request's optional `telegram_chat_id`. If it is missing,
  the notification step is skipped entirely.
- The bot token is configured **only on the server** (`TELEGRAM_BOT_TOKEN`). API callers
  never provide or see it.
- For API requests the server **never** falls back to the globally configured
  `TELEGRAM_CHAT_ID`; a request without `telegram_chat_id` sends nothing, so a public
  caller cannot accidentally message the project owner's chat.
- If the bot token is missing, planning still succeeds and the plan is returned; the
  delivery failure is reported as a note/error on the plan.
- Exactly one notification is sent per request.

To find your own chat ID, message your bot on Telegram and then call
`https://api.telegram.org/bot<YOUR_BOT_TOKEN>/getUpdates`; the numeric `chat.id` in the
response (for example `123456789`) is the value to pass as `telegram_chat_id`. Never
commit real tokens or chat IDs.

## Running the workflow directly from Python

```python
import asyncio

from travel_agent.graph import graph
from travel_agent.schemas import TravelRequest
from travel_agent.state import create_initial_state
from travel_agent.tracing import run_config


async def main() -> None:
    request = TravelRequest(
        origin="Warsaw, Poland",
        destination="London, United Kingdom",
        departure_date="2026-12-15",
        return_date="2026-12-18",
        adults=1,
        interests=["history", "architecture", "museums", "local food"],
        travel_pace="moderate",
    )
    result = await graph.ainvoke(create_initial_state(request), run_config())
    print(result.get("final_plan"))
    print(result.get("notes"))


asyncio.run(main())
```

## Deploying on Render

The repository does not ship a `render.yaml` or a Dockerfile, so deploy as a Render **Web
Service** configured in the dashboard.

1. Push the repository to GitHub and create a Render account.
2. In Render, choose **New → Web Service** and connect the repository.
3. Configure the service:
   - **Environment / runtime:** Python.
   - **Python version:** taken from `.python-version` / `requires-python` (`3.13`).
   - **Build Command:**
     ```bash
     curl -LsSf https://astral.sh/uv/install.sh | sh && export PATH="$HOME/.local/bin:$PATH" && uv sync --frozen
     ```
   - **Start Command:**
     ```bash
     export PATH="$HOME/.local/bin:$PATH" && uv run uvicorn travel_agent.main:app --host 0.0.0.0 --port $PORT
     ```
   - **Health Check Path:** `/health`
4. Add the environment variables from [Configuration](#configuration) in the Render
   dashboard (at minimum `GEMINI_API_KEY`, `SERPAPI_API_KEY`, `GEOAPIFY_API_KEY`,
   `OPENROUTESERVICE_API_KEY`, `TELEGRAM_BOT_TOKEN`). Set `TRACING_RUN_TYPE=prod`. Do not
   commit secrets; enter them only in the dashboard.
5. Choose an instance type. The **free** instance type works but has limitations (see
   [Free-tier limitations](#free-tier-limitations)).
6. Deploy. Once live, the API and Swagger UI are served over HTTPS:
   `https://<your-service>.onrender.com/docs`.

Notes:

- The build command mirrors the CI approach: install `uv`, then install from the committed
  `uv.lock` with `uv sync --frozen`.
- `$PORT` is provided by Render; the start command binds Uvicorn to it.
- Render's free instance type has no persistent disk. The application does not require
  persistence, so this is not a functional problem, but it also means no state survives a
  restart.
- `langgraph-checkpoint-postgres` is declared as a dependency but is **not** currently
  attached to the graph, so no database is required to deploy.

## Testing and linting

```bash
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
```

Tests use mocks for all external APIs and make no real network calls, and they set the
tracing run type to `pytest`. Running the smoke scripts (`scripts/*.py`) is separate and
*does* make real API calls.

## Continuous integration

GitHub Actions runs the test suite and linting on every push and pull request. The
workflow is defined in [`.github/workflows/ci.yml`](.github/workflows/ci.yml). It installs
`uv` (Astral's official installer, no Node.js), installs from the committed lockfile with
`uv sync --frozen`, runs `uv run pytest -q`, and runs `uv run ruff check src tests`. It
requires no secrets because the tests use mocks.

## Free-tier limitations

This project is designed to run on free tiers of several providers. Quotas and rate limits
change over time — treat the figures below as directional and confirm the current numbers
in each provider's dashboard or documentation. All of them are consumed by the smoke
scripts, so avoid unnecessary runs.

| Provider | Free-tier constraint (verify current limits) | Practical consequence |
|---|---|---|
| **Google Gemini** | The free tier is **rate-limited** (requests per minute/day and tokens) with limits that vary by model and region. Requests over the limit return HTTP `429`. | Bursty or repeated planning runs can be throttled. When an agent call is throttled, the affected branch degrades to a partial result with a note instead of failing the whole plan. A lower `GEMINI_MODEL` or slower cadence helps; the paid tier raises limits. |
| **SerpApi** | The free plan includes a small number of Google searches per month (documented around 100 at the time of writing). Each flight search and each hotel search consumes searches. | Only a few complete planning runs per month on the free plan. Prefer running the unit tests (mocked) over the end-to-end smoke script during development. |
| **Geoapify** | The free plan is credit-based with a daily allowance; each places/geocoding request consumes credits. | Each planning run performs several destination searches (attractions, restaurants, other places, geocoding, airports). Heavy testing can exhaust the daily allowance and cause destination research to return partial or empty results. |
| **OpenRouteService** | The free plan has limited daily requests and lower rate limits than paid tiers. | If the routing quota is exhausted, walking routes/durations cannot be computed. The itinerary is still produced, but walk legs are omitted and the affected days are reported as unrouted (`route data unavailable`) rather than with fabricated distances. |
| **Open-Meteo** | No API key, but the forecast **horizon is limited** to a short range (the app's weather tool defaults to a 7-day window; the API supports up to 16 days). | Trips further in the future have no forecast. The plan reports `forecast_available: false` (or omits weather) rather than inventing data. This is a data-availability limit, not an error. |
| **Render (free web service)** | Free instances **spin down after a period of inactivity** and cold-start on the next request; free instance-hours and bandwidth are limited; there is no persistent disk. | The first request after idle is slow (cold start) on top of the already long, synchronous planning call. Combined with `POST /api/v1/trips`, the caller may wait a long time; use the `/health` endpoint for probing and expect cold starts. |
| **LangSmith (optional)** | The free developer plan has a limited number of traces per month. | Enabling tracing on many smoke runs can exhaust the free trace allowance. Only traces are affected; the application works without tracing (`TRACING_RUN_TYPE` unset or `LANGSMITH_TRACING` off). |

Design consequences that follow from these limits (implemented behavior):

- **Provider failures degrade gracefully.** Agent and provider errors are captured as
  `notes`/`errors` on the plan instead of aborting the whole run, and a plan is returned
  whenever a usable result can be assembled. The API only returns `502` when no usable plan
  can be produced.
- **No cross-currency totalling.** If flight and hotel prices are not all in the requested
  currency, `estimated_total_cost` is `null` and `notes` explains that no conversion is
  applied, rather than adding unlike currencies.
- **No fabricated data.** Missing returns, unverified coordinates, missing routes, and
  missing forecasts are surfaced as notes or omitted, not invented.

## Current implementation notes and limitations

- **Planning is synchronous and long-running.** `POST /api/v1/trips` runs the whole
  workflow inside the request; there is no background job, queue, or progress endpoint.
- **No durability/persistence.** `langgraph-checkpoint-postgres` is a declared dependency,
  but `build_graph()` does not attach a checkpointer, so workflow state is not persisted.
- **No booking, payment, or purchasing.** The plan only links to provider pages.
- **Round trips show only complete options.** Because the flight search performs a single
  return-flight continuation, a round-trip search typically yields one complete option
  (outbound + return). Outbound-only results are not presented as complete round trips.
- **Airport discovery is capped.** At most the 10 most relevant international airports
  (by valid IATA code, then distance) are returned per location.
- **The `ai-travel-planner` console entry point** in `pyproject.toml` points at a module
  (`ai_travel_planner`) that does not exist in this repository; run the app with `uvicorn`
  as shown above.
- **`PROJECT_CONTEXT.md`** is an internal development-context document. It contains design
  intent and some forward-looking notes that are not all implemented; treat the source code
  and this README as the source of truth for current behavior.
