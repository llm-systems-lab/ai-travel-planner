# AI Travel Planner

[![CI](https://github.com/llm-systems-lab/ai-travel-planner/actions/workflows/ci.yml/badge.svg)](https://github.com/llm-systems-lab/ai-travel-planner/actions/workflows/ci.yml)

An AI-powered travel-planning service — a FastAPI backend plus a React frontend — that
turns a structured travel request into a researched, day-by-day travel plan and
(optionally) delivers it through Telegram.

**Live Demo:** [thankful-stone-09f8a5e10.5.azurestaticapps.net](https://thankful-stone-09f8a5e10.5.azurestaticapps.net)
— the React frontend is hosted on Azure Static Web Apps and the FastAPI backend runs on
Render. The deployed site is password-protected: you need the shared access password to
open it and plan a trip.

Given a request — origin, destination, dates, travellers, interests and pace — the
workflow researches flights and hotels, discovers destination places and weather, selects
the best flight + hotel combination within the budget, builds a multi-day itinerary with
walking routes, validates everything deterministically, and returns a `TravelPlan` through
a REST API. For requests that include a `telegram_chat_id`, it also sends the plan to that
Telegram chat.

It is built as a multi-agent [LangGraph](https://langchain-ai.github.io/langgraph/)
workflow of four OpenRouter-backed agents on top of
[Model Context Protocol](https://modelcontextprotocol.io/) (MCP) tool servers. The LLM
agents do the research, planning and option selection; the application deterministically
parses provider responses, validates results, and enforces the trip budget.

> It researches and presents options; it does **not** perform bookings, payments, or
> purchases. The user follows the provider links to book. The project ships both a REST API
> (documented through Swagger UI at `/docs`) and a React frontend (see `frontend/`) for
> planning trips and viewing saved results.

## Table of contents

- [Architecture](#architecture)
- [Features](#features)
- [Technology stack](#technology-stack)
- [Architecture detail](#architecture-detail)
- [Project structure](#project-structure)
- [Environment variables and API keys](#environment-variables-and-api-keys)
- [Local installation and startup](#local-installation-and-startup)
- [Using the agent through Swagger (`/docs`)](#using-the-agent-through-swagger-docs)
- [Generation Time](#generation-time)
- [Telegram notifications](#telegram-notifications)
- [Running the workflow directly from Python](#running-the-workflow-directly-from-python)
- [Deploying on Render](#deploying-on-render)
- [Testing and linting](#testing-and-linting)
- [Continuous integration](#continuous-integration)
- [Free-tier limitations](#free-tier-limitations)
- [Current implementation notes and limitations](#current-implementation-notes-and-limitations)

## Architecture

![AI Travel Planner architecture](docs/architecture.svg)

The diagram (`docs/architecture.svg`) shows the entrypoints, the LangGraph orchestrator,
the four LLM agents (Transport, Destination, Itinerary, Selection), the five MCP tool
servers, and the external providers. See [Architecture detail](#architecture-detail) for
components and responsibilities.

## Features

Implemented in this repository:

- **Multi-agent orchestration with LangGraph.** A `TravelState` graph runs the Transport
  and Destination agents in parallel, then a combined flight + hotel selection step, the
  Itinerary Agent, finalization, and (conditionally) notification.
- **Four LLM agents** (Transport, Destination, Itinerary, Selection) powered by OpenRouter
  via LangChain, each producing validated Pydantic structured output.
- **Five MCP tool servers** over stdio: Travel Search, Travel Discovery, Travel
  Conditions, Travel Geography, and Travel Notification.
- **Model-assisted selection with a deterministic fallback.** Python builds and filters the
  flight + hotel candidate combinations (at most 15), then a tool-less Selection Agent picks
  one. Python validates the returned id and always falls back to a deterministic quality
  choice when the model is unavailable, errors, or returns an invalid or over-budget choice.
- **Budget as a hard ceiling for the selection.** When a `total_budget` is set, only
  flight + hotel combinations whose comparable total is within it are eligible for the
  Selection Agent; if nothing fits, the cheapest available combination is selected and the
  plan reports that the budget could not be met. Leaving budget unspent is never penalised.
  The returned hotels are grouped by the remaining budget (up to 6 within budget, 3 within
  30% above it, and 3 further above it, capped at 12), with empty groups omitted and the
  within-budget (or cheapest fallback) hotel always selected.
- **Deterministic parsing and guardrails around the LLM**, using the actual provider
  responses:
  - `flights.py` re-parses the SerpApi flight response into `FlightOption` records and
    scores them for quality.
  - `hotels.py` re-parses hotel properties and scores them for quality, preserves verified
    hotel photo URLs, and groups hotels into budget tiers.
  - `places.py` re-extracts Geoapify places, merges/deduplicates them, and sizes the
    research target to the trip length (roughly 3-5 places per day).
  - `weather.py` re-parses the Infoplaza forecast.
  - `itinerary.py` validates the itinerary (times, overlaps, coordinates) with a bounded
    correction loop.
- **Correct round-trip handling.** Only flight options that contain both an outbound and a
  return segment are presented as round trips; outbound-only options are never shown as
  complete round trips.
- **Currency-aware pricing.** The requested currency is forwarded to the hotel search and
  recorded only when the provider confirms it; ambiguous price symbols are never assumed.
  `estimated_total_cost` is the selected flight plus the selected hotel, and is `null` when
  either price is missing or not in the requested currency.
- **Airport discovery with a predictable limit.** Nearby international airports are
  discovered by Geoapify (fixed 100 km radius, 50-result page) and capped at the 10 most
  relevant IATA codes per location.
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
| langchain-openai | OpenRouter (OpenAI-compatible) LLM provider for every agent |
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
- `rank_hotels` selects the flight + hotel combination (see
  [Transport selection](#transport-selection)).
- `itinerary_agent` waits for both research branches, then the application backfills
  coordinates, computes walking routes with OpenRouteService, validates the itinerary and
  runs a bounded correction loop.
- `finalize_plan` assembles and validates the `TravelPlan` (or reports that no usable plan
  could be produced).
- `notify_user` delivers the plan via Telegram, but only when a usable plan exists **and**
  the request supplied a `telegram_chat_id`.

Graph definition: `src/travel_agent/graph/builder.py`. Nodes and the deterministic
helpers live in `src/travel_agent/graph/nodes.py`.

### Transport selection

After both research agents finish, `src/travel_agent/selection.py` builds candidate
flight + hotel combinations. With a budget, only combinations whose comparable total (both
prices in the requested currency) is within `total_budget` are eligible.

When two or more eligible candidates exist, the tool-less Selection Agent
(`agents/selection.py`) receives the compact, normalized candidate list and returns a
`combination_id` and a short explanation. Python validates the returned id against its own
candidate table and reorders the chosen pair to the front of the plan; the model never
provides prices or options. On any failure — fewer than two candidates, the model being
unavailable, an invalid id, or an over-budget choice — the deterministic quality selection
is used instead, so the budget ceiling is always enforced. Rate limits are not retried for
the Selection Agent (it falls back immediately).

Independently of the candidate selection, the returned `hotel_options` are grouped by the
remaining budget: up to 6 hotels within budget, up to 3 within 30% above it, and up to 3
further above it (at most 12 in total). Empty groups are omitted, a hotel never appears
twice, and the selected hotel is always included and listed first.

### Agents (OpenRouter)

| Agent | Module | Responsibility | Tools |
|---|---|---|---|
| Transport Agent | `agents/transport.py` | Flights and hotels | `travel-discovery_geocode`, `travel-discovery_search_airports`, `travel-search_search_flights`, `travel-search_search_hotels` |
| Destination Agent | `agents/destination.py` | Attractions, restaurants, other places, weather | `geocode`, `search_places`, `get_weather_forecast` |
| Itinerary Agent | `agents/itinerary.py` | Day-by-day plan (no external tools) | — |
| Selection Agent | `agents/selection.py` | Picks the best flight + hotel combination from Python-built candidates (no external tools) | — |

Each agent returns validated structured output. All four agents share a single model
factory (`agents/model.py`) that builds one OpenRouter-backed `ChatOpenAI` and wraps each
Pydantic schema in an explicit LangChain `ToolStrategy`, so structured output is produced
through tool/function calling. The raw provider payloads are then re-parsed deterministically
by the application modules listed under [Features](#features).

### MCP servers

MCP servers expose tools; they are not agents. Agent tool calls go through LangChain's
`MCPAdapter` (`from langchain.mcp import MCPAdapter`), while the orchestrator's own calls
(routing and notification) use the project's async `MCPClient` (`mcp_client/`). All
servers run as separate subprocesses using stdio transport.

| MCP server | Module | Tools | Backed by |
|---|---|---|---|
| Travel Search | `mcp_servers/travel_search/server.py` | `search_flights`, `search_hotels` | SerpApi |
| Travel Discovery | `mcp_servers/travel_discovery/server.py` | `geocode`, `search_airports`, `search_places` | Geoapify |
| Travel Conditions | `mcp_servers/travel_conditions/server.py` | `get_weather_forecast` | Infoplaza |
| Travel Geography | `mcp_servers/travel_geography/server.py` | `get_directions`, `get_distance_matrix` | OpenRouteService |
| Travel Notification | `mcp_servers/travel_notification/server.py` | `send_travel_plan` | Telegram Bot API |

### External integrations

- **OpenRouter** — the single LLM provider for all four agents via an OpenAI-compatible
  client (model from `OPEN_ROUTER_MODEL`, default `deepseek/deepseek-v4.1-flash`). There is no
  fallback provider.
- **SerpApi** — Google Flights and Google Hotels.
- **Geoapify** — geocoding and place search (attractions, historic sights, museums,
  galleries, restaurants, airports). Place search uses one configurable
  `search_places` tool over a wide radius; the number of results scales with the trip
  length. Category identifiers are validated against an explicit allowlist before any
  request is made.
- **OpenRouteService** — walking directions and distance matrices used to validate and
  enrich the itinerary.
- **Infoplaza** — daily weather forecasts (Weather Forecast API, API key required).
- **Telegram Bot API** — delivery of the completed plan.
- **LangSmith** — optional tracing.

Provider clients live under `src/travel_agent/integrations/`.

## Project structure

```text
src/travel_agent/
    agents/            transport.py, destination.py, itinerary.py, selection.py
    api/               routes.py (POST /api/v1/trips)
    graph/             builder.py (workflow), nodes.py (nodes + deterministic helpers)
    integrations/      serpapi/, geoapify/, openrouteservice/, infoplaza/, telegram/
    mcp_client/        client.py  (async stdio MCP client)
    mcp_servers/       travel_search/, travel_discovery/, travel_conditions/,
                       travel_geography/, travel_notification/
    config.py          pydantic-settings configuration
    main.py            FastAPI app (GET /health)
    schemas.py         Pydantic domain models
    state.py           TravelState (LangGraph state)
    flights.py         deterministic flight parsing and quality scoring
    hotels.py          deterministic hotel parsing, scoring and ranking
    places.py          deterministic Geoapify place extraction and merging
    selection.py       combined flight + hotel candidate building and validation
    weather.py         deterministic Infoplaza forecast parsing
    itinerary.py       itinerary validation and finalization
    http_logging.py    safe application-level HTTP logging
frontend/              React + TypeScript (Vite) SPA: API client, trip form, results, history
tests/                 unit tests (no real external API calls)
scripts/               per-component and end-to-end smoke tests (real API calls)
```

## Environment variables and API keys

### Prerequisites

- Python 3.13+ (see `.python-version`)
- [uv](https://docs.astral.sh/uv/)
- API keys for OpenRouter, SerpApi, Geoapify, OpenRouteService, and a Telegram bot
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
| `OPEN_ROUTER_API_KEY` | Yes | OpenRouter API key; the single LLM provider for all four agents |
| `OPEN_ROUTER_MODEL` | No | Model name (default: `deepseek/deepseek-v4.1-flash`) |
| `OPEN_ROUTER_BASE_URL` | No | OpenRouter endpoint (default: `https://openrouter.ai/api/v1`) |
| `SERPAPI_API_KEY` | Yes | SerpApi key for flights and hotels |
| `GEOAPIFY_API_KEY` | Yes | Geoapify key for geocoding, places, and airports |
| `OPENROUTESERVICE_API_KEY` | Yes | OpenRouteService key for directions and distance matrices |
| `INFOPLAZA_API_KEY` | Yes | Infoplaza key for weather forecasts (Travel Conditions MCP server only; sent as `X-API-Key`) |
| `TELEGRAM_BOT_TOKEN` | Yes | Telegram bot token (server-side only; never exposed to API callers) |
| `TELEGRAM_CHAT_ID` | No | Default chat ID for server-side/script runs. **Not** used as a fallback for API requests, which must supply `telegram_chat_id` themselves. |
| `CORS_ALLOW_ORIGINS` | No | Comma-separated browser origins allowed to call the API (default `http://localhost:5173`). |
| `DATABASE_URL` | No | Neon PostgreSQL connection string (pooled string supported; `?sslmode=require`). Enables saved-trip persistence. When unset, planning still works but the trip-history endpoints return `503`. |
| `LANGSMITH_TRACING` | No | Enables LangSmith tracing (`true`/`false`) |
| `LANGSMITH_API_KEY` | No | LangSmith API key (when tracing) |
| `LANGSMITH_PROJECT` | No | LangSmith project name (when tracing) |
| `TRACING_RUN_TYPE` | No | Classifies the run as `prod`, `smoke` or `pytest` (written only as the `run_type` metadata attribute). Set to `prod` on Render; the smoke scripts force `smoke` and the test suite forces `pytest`. Unset locally attaches nothing; an invalid value raises an error. |
| `CORS_ALLOW_ORIGINS` | No | Comma-separated browser origins allowed to call the API (default `http://localhost:5173`). Add the deployed frontend origin (for example the Azure Static Web Apps URL) for production; no code change is needed. |
| `APP_ACCESS_PASSWORD` | Yes | Shared password that callers exchange for a 24-hour access token at `POST /api/v1/auth/access`; required to open the deployed frontend/API. |
| `APP_ACCESS_TOKEN_SECRET` | Yes | Server-side secret (HS256) that signs the access token; never expose or commit it. |

### Where to get the keys

- OpenRouter: <https://openrouter.ai/keys>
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

Core routes:

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Liveness probe. Returns `{"status": "ok"}`. |
| `POST` | `/api/v1/trips` | Plan a trip from a `TravelRequest` and return a `TravelPlan`. |
| `GET` | `/api/v1/trips` | List the client's saved trips, newest first. |
| `GET` | `/api/v1/trips/{id}` | Retrieve a saved trip with its full plan. |
| `DELETE` | `/api/v1/trips/{id}` | Delete a saved trip. |

Trips are saved for the client identified by the required `X-Client-ID` UUID
header; reads and deletes are scoped to that client (another client's trip is
`404`). Persistence requires `DATABASE_URL`; otherwise history returns `503` and
planning still works.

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
    "days": [ { "date": "2026-12-15", "temperature_max": 9.0, "wind_speed_max": 15.0 } ]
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

- **`flight_options`** / **`hotel_options`** — ordered with the selected combination first.
  For round trips the return leg lives on the same `FlightOption` via the `return_*` fields;
  an option is only shown when it is a complete round trip (or a valid one-way when that
  applies). Hotel prices carry the currency the provider actually used, and `currency` is
  `null` rather than guessed when it cannot be established reliably. Hotel options may
  carry verified `images` (absolute URLs only) when the provider returned photos.
- **`hotel_categories`** — the same hotels grouped into `Budget`/`Comfort`/`Premium` (all
  three keys always present), ranked by quality within each and capped to 5 per category
  for display. The selected hotel and the AI-recommended hotel are always kept visible;
  the full, uncapped set stays in `hotel_options`.
- **`ai_recommended_hotel`** — the hotel recommended when the plan was generated. It
  stays fixed when you re-select a different hotel, so it is separate from
  `selected_hotel`.
- **`estimated_total_cost`** — the selected flight price plus the selected hotel total. It
  is `null` when either selected option or price is missing, or when the two prices are not
  both in the requested currency (no conversion is applied); `notes` explains why.
- **`weather`** — `forecast_available` indicates whether the provider covers the trip
  dates. Far-future trips may have no forecast.
- **`itinerary`** — day-by-day activities; activity coordinates and walking legs are
  filled in only when they could be verified/routed.
- **`notes`** — human-readable caveats such as missing return flights, unverified
  coordinates, unrouted legs, or unavailable weather; it also records the Selection Agent's
  choice and any budget note.

### Error responses

```json
{ "detail": "Travel planning failed. Please try again later." }
```

- `422 Unprocessable Entity` — the request body failed validation (missing field,
  `return_date` not later than `departure_date`, trip longer than 90 days, and so on).
- `502 Bad Gateway` — the workflow raised an error or produced no usable plan. Internal
  details are not exposed.

## Generation Time

Trip planning typically takes around **4–5 minutes** from submission to result.

The project uses free-tier LLM models and free API services. Model response times, API rate
limits, provider latency, and cold starts can all affect execution time, so the actual
generation time may vary.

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
   dashboard (at minimum `OPEN_ROUTER_API_KEY`, `SERPAPI_API_KEY`, `GEOAPIFY_API_KEY`,
   `OPENROUTESERVICE_API_KEY`, `INFOPLAZA_API_KEY`, `TELEGRAM_BOT_TOKEN`). Set
   `TRACING_RUN_TYPE=prod` and, for
   trip history, `DATABASE_URL` (Neon). Do not commit secrets; enter them only in the
   dashboard.
5. Choose an instance type. The **free** instance type works but has limitations (see
   [Free-tier limitations](#free-tier-limitations)).
6. Deploy. Once live, the API and Swagger UI are served over HTTPS:
   `https://<your-service>.onrender.com/docs`.

Notes:

- The build command mirrors the CI approach: install `uv`, then install from the committed
  `uv.lock` with `uv sync --frozen`.
- `$PORT` is provided by Render; the start command binds Uvicorn to it.
- Render's free instance type has no persistent disk. Trip history is stored in Neon
  (`DATABASE_URL`), not on the instance, so nothing relies on local disk; without
  `DATABASE_URL` planning still works but history is unavailable.
- Apply the database schema with `uv run alembic upgrade head` (against the Neon
  `DATABASE_URL`) before using the trip-history endpoints.
- `langgraph-checkpoint-postgres` is declared as a dependency but is **not** currently
  attached to the graph, so workflow state is not checkpointed; `DATABASE_URL` is used only
  to persist completed `TravelPlan`s.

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
| **OpenRouter** | The free/shared tier is **rate-limited** (requests per minute/day and tokens) with limits that vary by model. Requests over the limit return HTTP `429`. | Bursty or repeated planning runs can be throttled. A run makes one call per research/planning agent plus at most one Selection call (skipped when fewer than two eligible candidates exist); the Selection Agent is not retried on `429` and falls back immediately. When another agent call is throttled, that branch degrades to a partial result with a note instead of failing the whole plan. A cheaper `OPEN_ROUTER_MODEL` or slower cadence helps; higher tiers raise limits. |
| **SerpApi** | The free plan includes a small number of Google searches per month (documented around 100 at the time of writing). Each flight search and each hotel search consumes searches. | Only a few complete planning runs per month on the free plan. Prefer running the unit tests (mocked) over the end-to-end smoke script during development. |
| **Geoapify** | The free plan is credit-based with a daily allowance; each places/geocoding request consumes credits. | Each planning run performs several destination searches (wide-radius place searches for sightseeing and restaurants, plus geocoding and airports). Heavy testing can exhaust the daily allowance and cause destination research to return partial or empty results. |
| **OpenRouteService** | The free plan has limited daily requests and lower rate limits than paid tiers. | If the routing quota is exhausted, walking routes/durations cannot be computed. The itinerary is still produced, but walk legs are omitted and the affected days are reported as unrouted (`route data unavailable`) rather than with fabricated distances. |
| **Infoplaza** | API key required; the forecast **horizon is limited** (the app's weather tool defaults to a 7-day window; the daily horizon supports up to 15 days). | Trips further in the future have no forecast. The plan reports `forecast_available: false` (or omits weather) rather than inventing data. This is a data-availability limit, not an error. |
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
- **No workflow durability.** `langgraph-checkpoint-postgres` is a declared dependency,
  but `build_graph()` does not attach a checkpointer, so workflow state is not persisted.
  Completed `TravelPlan`s are saved to the `trips` table when `DATABASE_URL` is configured.
- **No booking, payment, or purchasing.** The plan only links to provider pages.
- **Selection is model-assisted with a deterministic fallback.** The Selection Agent runs
  only when at least two eligible candidates exist and the OpenRouter model is available; its choice is
  used only after Python validates the id and the budget, otherwise the deterministic
  selection is used.
- **Round trips show only complete options.** Because the flight search performs a single
  return-flight continuation, a round-trip search typically yields one complete option
  (outbound + return). Outbound-only results are not presented as complete round trips.
- **Airport discovery is capped.** At most the 10 most relevant international airports
  (by valid IATA code, then distance) are returned per location.
- **The `ai-travel-planner` console entry point** in `pyproject.toml` points at a module
  (`ai_travel_planner`) that does not exist in this repository; run the app with `uvicorn`
  as shown above.
- **`AGENTS.md`** is the agent-facing development-context document. `README.md` remains the
  user-facing guide; treat the source code, `README.md`, and `AGENTS.md` as the source of
  truth for current behavior.
