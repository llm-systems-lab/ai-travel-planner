# AI Travel Planner

[![CI](https://github.com/llm-systems-lab/ai-travel-planner/actions/workflows/ci.yml/badge.svg)](https://github.com/llm-systems-lab/ai-travel-planner/actions/workflows/ci.yml)

An AI-powered travel-planning backend that turns a structured travel request into a
researched, day-by-day travel plan and delivers it through Telegram.

Given a request (origin, destination, dates, travellers, interests, pace), the agent
researches flights and hotels, discovers destination places and weather, builds a
multi-day itinerary with walking routes, validates it deterministically, and sends the
final plan to a Telegram chat. It is built as a multi-agent [LangGraph](https://langchain-ai.github.io/langgraph/)
workflow on top of [Model Context Protocol](https://modelcontextprotocol.io/) (MCP) tool
servers.

> This is a backend/service project. It researches and presents options; it does **not**
> perform bookings, payments, or purchases. The user follows the provider links to book.

## Architecture

![AI Travel Planner architecture](docs/architecture.svg)

## Key features

- **Multi-agent orchestration with LangGraph.** A `TravelState` graph runs the Transport
  and Destination agents in parallel, then hotel ranking, the Itinerary Agent,
  finalization, and notification.
- **Three LLM agents** (Transport, Destination, Itinerary) powered by Google Gemini via
  LangChain, each returning validated Pydantic structured output.
- **Five MCP tool servers** over stdio: Travel Search, Travel Discovery, Travel
  Conditions, Travel Geography, and Travel Notification.
- **Deterministic guardrails around the LLM**, including an explicit Geoapify category
  allowlist, deterministic place extraction and merging, deterministic hotel parsing and
  ranking, itinerary validation with bounded correction, OpenRouteService routing, and a
  final quality gate.
- **Coordinate provenance** so GPS points that came from the model (rather than Geoapify)
  are not presented as verified routes.
- **Telegram delivery** with message-length splitting.
- **REST API** exposing `POST /api/v1/trips` to run the workflow and return a `TravelPlan`,
  plus `GET /health`.
- **Structured, validated domain models** and safe application-level HTTP logging
  (no secrets, no full URLs).

## Architecture overview

The orchestrator is a LangGraph state machine (not an LLM agent). It executes this flow:

```
START -> initialize -> (Transport Agent || Destination Agent) -> rank_hotels
      -> Itinerary Agent -> finalize_plan -> [ notify_user -> END ] or [ END ]
```

- **Orchestrator** (`graph/builder.py`, `graph/nodes.py`, `state.py`): initializes state,
  runs research in parallel, ranks hotels, generates the itinerary, assembles and
  validates the final `TravelPlan`, and delivers it. Shared state is the `TravelState`
  TypedDict; list fields use reducers where accumulation is intended.
- **Transport Agent** (`agents/transport.py`): researches flights and hotels. It geocodes
  the origin and destination, discovers international airports nearby, and searches
  flights (using the discovered IATA codes) and hotels. Hotels are re-parsed
  deterministically by `hotels.py`.
- **Destination Agent** (`agents/destination.py`): researches attractions, museums,
  restaurants, other places, and the weather forecast. Places are re-extracted
  deterministically by `places.py` from the raw Geoapify tool responses.
- **Itinerary Agent** (`agents/itinerary.py`): plans the day-by-day activities and times.
  It has no external tools; the application then backfills coordinates, computes walking
  routes with OpenRouteService, validates the schedule, runs a bounded correction loop,
  and finalizes the plan (`itinerary.py`, `graph/nodes.py`).

## MCP architecture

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

## Technology stack

| Technology | Purpose |
|---|---|
| Python 3.13 | Language and runtime |
| [uv](https://docs.astral.sh/uv/) | Dependency and environment management |
| FastAPI + Uvicorn | HTTP API and server |
| Pydantic v2 / pydantic-settings | Domain models and configuration |
| LangChain (`langchain[mcp]`) | LLM agents and MCP integration |
| LangGraph | Workflow orchestration |
| langchain-google-genai | Google Gemini LLM provider |
| MCP Python SDK (`mcp`) | MCP servers and client |
| httpx | Async HTTP for external APIs |
| pytest / pytest-asyncio | Tests |
| Ruff | Linting and formatting |

### External API providers

- **Google Gemini** - the LLM for all three agents.
- **SerpApi** - Google Flights and Google Hotels.
- **Geoapify** - geocoding and place search (attractions, restaurants, museums, airports).
- **OpenRouteService** - walking directions and distance matrices.
- **Open-Meteo** - weather forecasts (no API key required).
- **Telegram Bot API** - delivery of the completed plan.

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
    hotels.py          deterministic hotel parsing and ranking
    places.py          deterministic Geoapify place extraction and merging
    itinerary.py       itinerary validation and finalization
    http_logging.py    safe application-level HTTP logging
tests/                 unit tests (no real external API calls)
scripts/               per-component and end-to-end smoke tests
docs/architecture.svg  architecture diagram
```

## Prerequisites and environment variables

- Python 3.13+
- [uv](https://docs.astral.sh/uv/)
- API keys for Gemini, SerpApi, Geoapify, OpenRouteService, and a Telegram bot.

Environment variables are loaded from a `.env` file (see `.env.example`, which is the
source of truth):

| Variable | Required | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | Yes | Google Gemini API key for the agents (`GOOGLE_API_KEY` is also accepted) |
| `GEMINI_MODEL` | No | Gemini model name (default: `gemini-3.5-flash-lite`) |
| `SERPAPI_API_KEY` | Yes | SerpApi key for flights and hotels |
| `GEOAPIFY_API_KEY` | Yes | Geoapify key for geocoding, places, and airports |
| `OPENROUTESERVICE_API_KEY` | Yes | OpenRouteService key for directions and distance matrices |
| `TELEGRAM_BOT_TOKEN` | Yes | Telegram bot token (server-side only; never sent to API callers) |
| `TELEGRAM_CHAT_ID` | No | Default chat ID for server-side/script runs. **Not** used as a fallback for API requests, which must supply `telegram_chat_id` themselves. |
| `LANGSMITH_TRACING` | No | Enables LangSmith tracing (`true`/`false`) |
| `LANGSMITH_API_KEY` | No | LangSmith API key (if tracing) |
| `LANGSMITH_PROJECT` | No | LangSmith project name (if tracing) |
| `TRACING_RUN_TYPE` | No | Classifies the LangSmith run as `prod`, `smoke` or `pytest` (written only as the `run_type` metadata attribute). Set to `prod` on Render; the smoke scripts force `smoke` and the test suite forces `pytest`. Unset locally attaches nothing; invalid values raise an error. Deliberately not prefixed with `LANGSMITH_` so the SDK does not also echo it into metadata. |

Never commit your real `.env` file or any secrets.

## Installation and setup

```bash
# Clone and enter the repository
git clone <repository-url>
cd ai-travel-planner

# Install dependencies (creates/updates the virtual environment)
uv sync

# Create your local environment file and fill in the values
cp .env.example .env
```

## Running the application

Start the FastAPI application with Uvicorn:

```bash
uv run uvicorn travel_agent.main:app --reload
```

The app starts on `http://127.0.0.1:8000`.

To run the full end-to-end workflow (makes real external API calls and sends a Telegram
message), use the workflow smoke test. It contains the request parameters at the top of
the file:

```bash
uv run python scripts/travel_workflow_smoke_test.py
```

Component smoke tests are also available under `scripts/` (for example
`transport_agent_smoke_test.py`, `destination_agent_smoke_test.py`,
`itinerary_agent_smoke_test.py`, and per-MCP-server scripts).

## API

FastAPI serves the REST API and interactive documentation automatically:

- Swagger UI: `http://127.0.0.1:8000/docs`
- OpenAPI schema: `http://127.0.0.1:8000/openapi.json`

Two routes are available:

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Liveness probe. Returns `{"status": "ok"}`. |
| `POST` | `/api/v1/trips` | Plan a trip from a `TravelRequest` and return a `TravelPlan`. |

### `POST /api/v1/trips`

- **Method / path:** `POST /api/v1/trips`
- **Content type:** `application/json`
- **Body:** a [`TravelRequest`](src/travel_agent/schemas.py) (`origin`, `destination`,
  `departure_date`, `return_date`, `adults`, and optional fields).
- **Response:** `200 OK` with the generated [`TravelPlan`](src/travel_agent/schemas.py)
  as JSON.
- **Errors:** `422 Unprocessable Entity` for an invalid request body; `502 Bad Gateway`
  when the workflow could not produce a usable plan (a generic message is returned and
  internal errors are not exposed).

The endpoint invokes the existing LangGraph workflow asynchronously. The workflow's
`notify_user` node is responsible for Telegram delivery, so the endpoint never sends a
notification of its own. Planning runs synchronously within the request and can take a
while because it performs live flight, hotel, place, weather, and routing research.

#### Example `curl` without a Telegram notification

When `telegram_chat_id` is omitted, no notification is sent.

```bash
curl -X POST http://127.0.0.1:8000/api/v1/trips \
  -H "Content-Type: application/json" \
  -d '{
    "origin": "Warsaw, Poland",
    "destination": "London, United Kingdom",
    "departure_date": "2026-12-15",
    "return_date": "2026-12-18",
    "adults": 1,
    "interests": ["history", "architecture", "museums", "local food"],
    "travel_pace": "moderate"
  }'
```

#### Example `curl` with a Telegram notification

Provide your own `telegram_chat_id` to have the plan delivered to that chat:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/trips \
  -H "Content-Type: application/json" \
  -d '{
    "origin": "Warsaw, Poland",
    "destination": "London, United Kingdom",
    "departure_date": "2026-12-15",
    "return_date": "2026-12-18",
    "adults": 1,
    "interests": ["history", "architecture", "museums", "local food"],
    "travel_pace": "moderate",
    "telegram_chat_id": "123456789"
  }'
```

### Telegram notifications

- The recipient is taken from the request's optional `telegram_chat_id`. If it is missing,
  the notification step is skipped entirely.
- The bot token is configured **only on the server** (`TELEGRAM_BOT_TOKEN` in the server's
  environment). API callers never provide or see it.
- For API requests the server **never** falls back to the globally configured
  `TELEGRAM_CHAT_ID`; a request without `telegram_chat_id` does not send anything, so a
  public caller cannot accidentally message the project owner's chat.
- If the server's bot token is missing, planning still succeeds and the plan is returned;
  the delivery failure is reported only as a note/error on the plan.
- Exactly one notification is sent per request.

To find your own chat ID, message your bot on Telegram and then call
`https://api.telegram.org/bot<YOUR_BOT_TOKEN>/getUpdates`; the numeric `chat.id` in the
response (for example `123456789`) is the value to pass as `telegram_chat_id`. Never commit
real tokens or chat IDs.

#### Request body (`TravelRequest`)

```json
{
  "origin": "Warsaw, Poland",
  "destination": "London, United Kingdom",
  "departure_date": "2026-12-15",
  "return_date": "2026-12-18",
  "adults": 1,
  "children_ages": [],
  "total_budget": 4000,
  "currency": "EUR",
  "interests": ["history", "architecture", "museums", "local food"],
  "travel_pace": "moderate",
  "hotel_preferences": ["central"],
  "transport_preferences": [],
  "additional_notes": "Prefer walking where practical.",
  "telegram_chat_id": null
}
```

#### Response body (`TravelPlan`)

The response mirrors `TravelPlan`. Lists may be empty or partial depending on what the
providers returned:

```json
{
  "request": { "...": "the request as submitted" },
  "flight_options": [],
  "hotel_options": [],
  "weather": null,
  "places": [],
  "itinerary": [],
  "estimated_total_cost": null,
  "currency": "EUR",
  "notes": ["..."]
}
```

#### Error responses

```json
{ "detail": "Travel planning failed. Please try again later." }
```

- `422`: the request body failed validation (for example a missing required field, or a
  `return_date` that is not later than `departure_date`).
- `502`: the workflow raised an error or produced no usable plan.

#### Running the workflow directly

The compiled workflow is also invocable in Python:

```python
import asyncio

from travel_agent.graph import graph
from travel_agent.schemas import TravelRequest
from travel_agent.state import create_initial_state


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
    result = await graph.ainvoke(create_initial_state(request))
    print(result.get("final_plan"))
    print(result.get("notes"))


asyncio.run(main())
```

## Testing and linting

```bash
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
```

Tests use mocks for all external APIs and make no real network calls.

## Continuous integration

GitHub Actions runs the test suite and linting on every push to any branch and on every
pull request. The workflow is defined in
[`.github/workflows/ci.yml`](.github/workflows/ci.yml).

What it does:

- Checks out the repository and installs uv with Astral's official standalone installer
  (a shell step using `curl`, no Node.js), then verifies the installed version.
- Installs dependencies from the committed `uv.lock` with a frozen lockfile
  (`uv sync --frozen`). uv provides the Python version required by the project
  configuration (`.python-version` / `requires-python`).
- Runs `uv run pytest -q`.
- Runs `uv run ruff check src tests`.

The workflow requires no secrets or API keys; the tests use mocks and make no real
external API calls.

## Current limitations

Confirmed by the current implementation:

- **Planning is synchronous and long-running.** `POST /api/v1/trips` runs the whole
  workflow inside the request, so a single call can take a while and there is no
  background job, queue, or progress endpoint.
- **No durability/persistence.** Although `langgraph-checkpoint-postgres` is a declared
  dependency, `build_graph()` does not attach a checkpointer, so workflow state is not
  persisted.
- **Flights rely on LLM extraction.** Hotels and places are re-parsed deterministically,
  but flight options are mapped from the raw SerpApi response by the Transport Agent's
  structured output.
- **Provider quotas and horizons apply.** SerpApi has a limited free monthly quota, and
  Open-Meteo only serves weather within its forecast horizon (far-future dates may have
  no forecast).
- **No booking, payment, or purchasing.** The plan only links to provider pages.
- **The `ai-travel-planner` console entry point** in `pyproject.toml` points at a module
  (`ai_travel_planner`) that does not exist in this repository; run the app with
  `uvicorn` as shown above.
