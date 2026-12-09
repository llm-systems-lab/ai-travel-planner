# AGENTS.md

Agent-facing context for this repository. `README.md` is the user-facing guide;
this file is the source of operational truth for contributors and AI agents.
Keep it concise and current; verify against the source before relying on it.

## Project overview

AI Travel Planner is an AI-powered travel-planning app: a FastAPI **backend** plus a
**React frontend** (`frontend/`). A structured `TravelRequest` is researched (flights,
hotels, places, weather), a flight + hotel is selected within budget, a day-by-day
itinerary is built and validated, and a `TravelPlan` is returned over REST. If the request
supplies a `telegram_chat_id`, the plan is also sent to that Telegram chat.

Scope boundaries:

- **No bookings, payments, or purchases.** The app researches and presents options; the
  user follows provider links. It ships both the REST API (documented through Swagger UI at
  `/docs`) and the React frontend in `frontend/`.
- The orchestrator is a **LangGraph state machine**, not an LLM agent.
- LLM agents do research/planning; the application **deterministically** parses provider
  responses, validates results, enforces the budget, and never fabricates data.

## Technology stack

| Technology | Purpose |
|---|---|
| Python 3.13 (`requires-python = ">=3.13"`) | Language and runtime |
| uv | Dependency/environment management (`uv.lock` is committed) |
| FastAPI + Uvicorn | REST API and ASGI server |
| React + TypeScript + Vite | Frontend SPA (`frontend/`) for planning and viewing trips |
| PyJWT | Signed 24-hour access tokens for shared-password API access |
| Pydantic v2 / pydantic-settings | Domain models, validation, configuration |
| LangChain (`langchain[mcp]`) | LLM agents and MCP integration |
| LangGraph | Workflow orchestration |
| langchain-openai | OpenRouter (OpenAI-compatible) LLM provider for every agent |
| MCP Python SDK (`mcp`) | MCP servers and client |
| httpx | Async HTTP for external APIs |
| SQLAlchemy 2.0 (async) + asyncpg + Alembic | PostgreSQL (Neon) persistence for saved trips |
| LangSmith (optional) | Tracing |
| pytest / pytest-asyncio | Tests (mocked; no real network) |
| Ruff | Linting/formatting (`E,F,I,UP,B`, line length 88) |

Do not hardcode the model name; it comes from `OPEN_ROUTER_MODEL`. OpenRouter is the
single LLM provider for every agent — there is no Gemini or other fallback.

## Architecture

LangGraph orchestrator + **four OpenRouter-backed agents** + **five MCP tool servers** +
external providers. Diagram: `docs/architecture.svg`.

### Agents

| Agent | Module | Responsibility | Tools |
|---|---|---|---|
| Transport | `agents/transport.py` | Flights and hotels | `travel-discovery_geocode`, `travel-discovery_search_airports`, `travel-search_search_flights`, `travel-search_search_hotels` |
| Destination | `agents/destination.py` | Places (attractions, sights, museums, galleries, restaurants) and weather | `geocode`, `search_places`, `get_weather_forecast` |
| Itinerary | `agents/itinerary.py` | Day-by-day plan | none (no external tools) |
| Selection | `agents/selection.py` | Picks a flight + hotel combination from Python-built candidates | none (tool-less) |

Each agent returns validated Pydantic structured output. All four agents share a single
model factory — `agents/model.py` builds one OpenRouter-backed `ChatOpenAI` and wraps each
Pydantic schema in an explicit LangChain `ToolStrategy`, so structured output is produced
through tool/function calling (reliable across OpenRouter providers) rather than a
provider-native `json_schema` format. Raw provider payloads are then
re-parsed deterministically by `flights.py`, `hotels.py`, `places.py`, `weather.py`,
`itinerary.py`, and `selection.py`.

### MCP servers

MCP servers expose **tools**, not agents. Agent tool calls go through LangChain's
`MCPAdapter` (`from langchain.mcp import MCPAdapter`); orchestrator-internal calls
(routing, notification) use the project's async `MCPClient` (`mcp_client/`). All servers
run as separate subprocesses over **stdio**.

| MCP server | Module | Tools | Backed by |
|---|---|---|---|
| Travel Search | `mcp_servers/travel_search/server.py` | `search_flights`, `search_hotels` | SerpApi |
| Travel Discovery | `mcp_servers/travel_discovery/server.py` | `geocode`, `search_airports`, `search_places` | Geoapify |
| Travel Conditions | `mcp_servers/travel_conditions/server.py` | `get_weather_forecast` | Infoplaza |
| Travel Geography | `mcp_servers/travel_geography/server.py` | `get_directions`, `get_distance_matrix` | OpenRouteService |
| Travel Notification | `mcp_servers/travel_notification/server.py` | `send_travel_plan` | Telegram Bot API |

MCP rules:

- Keep MCP protocol output on **stdout**; send logs/debugging to **stderr**.
- Reuse shared API clients across requests via the server lifespan; close sessions,
  transports, and HTTP clients properly.
- Do not replace `langchain.mcp.MCPAdapter` with `langchain-mcp-adapters` without first
  checking dependency compatibility and the existing implementation.

## LangGraph workflow

```
START -> initialize -> (transport_agent || destination_agent) -> rank_hotels
      -> itinerary_agent -> finalize_plan -> [ notify_user -> END ] or [ END ]
```

- `initialize` seeds the workflow from the `TravelRequest`.
- `transport_agent` and `destination_agent` run **in parallel** on the same `TravelState`.
- `rank_hotels` builds flight + hotel candidates, selects one, and reorders options.
- `itinerary_agent` waits for both research branches, then backfills coordinates, computes
  walking routes with OpenRouteService, validates the itinerary, and runs a bounded
  correction loop.
- `finalize_plan` assembles/validates the `TravelPlan` (or reports no usable plan).
- `notify_user` sends the plan via Telegram **only** when a usable plan exists **and** the
  request supplied a `telegram_chat_id` (the server-configured `TELEGRAM_CHAT_ID` is never
  used as a fallback for API requests).

Graph: `graph/builder.py`. Nodes and deterministic helpers: `graph/nodes.py`.

### Transport selection

`selection.py` builds candidate flight + hotel combinations. The budget is guidance, not
a hard filter: with a budget, within-budget combinations are offered first, but
over-budget combinations priced in the requested currency are still offered (each flagged
with its own `within_budget`). When ≥2 candidates exist, the tool-less Selection Agent
receives the normalized candidate list and returns a `combination_id` + explanation;
Python validates the id and reorders the chosen pair to the front. The deterministic
selection still prefers a within-budget combination and falls back to the cheapest when
none fits, so the budget is respected by default, but the model may choose an
over-budget option. On any failure (<2 candidates, model unavailable, invalid id) the
deterministic quality selection is used. Selection is not retried on rate limits.

Every parsed hotel is preserved (duplicates collapsed to the cheapest copy), including
over-budget, unpriced and different-currency hotels — none are dropped for exceeding the
remaining budget. Build (`build_travel_plan`) groups the returned hotels into
`Budget`/`Comfort`/`Premium` (all three keys always present) by blending quality with a
price position relative to the remaining budget (or within the hotel's own currency when
no budget is comparable), ranks them by quality within each category, and exposes the
grouping as `TravelPlan.hotel_categories`. Each category is capped to
`MAX_HOTELS_PER_CATEGORY` (5) for presentation, always keeping the selected and
AI-recommended hotel visible; the capped-out hotels remain in the flat `hotel_options`
list (the full search results), where the generation-time selection is included and kept
first. Re-selecting a hotel updates only `selected_hotel` and the derived cost/notes; it
never reorders `hotel_options` or rebuilds `hotel_categories`, so the new selection keeps
its existing position. `build_travel_plan` records the generation-time recommendation as
`TravelPlan.ai_recommended_hotel`; it is distinct from `selected_hotel` and does not move
when the user re-selects a hotel.

## Directory structure

```text
src/travel_agent/
    agents/            model.py (shared factory), transport.py, destination.py,
                       itinerary.py, selection.py
    api/               routes.py (REST), streaming.py (SSE), auth.py (access tokens)
    graph/             builder.py (workflow), nodes.py (nodes + deterministic helpers)
    integrations/      serpapi/, geoapify/, openrouteservice/, infoplaza/, telegram/
    db/                base.py, models.py (Trip), engine.py, repository.py, dependencies.py
                       (async SQLAlchemy persistence for saved trips)
    mcp_client/        client.py  (async stdio MCP client)
    mcp_servers/       travel_search/, travel_discovery/, travel_conditions/,
                       travel_geography/, travel_notification/
    config.py          pydantic-settings configuration
    main.py            FastAPI app + GET /health + CORS
    paths.py           project-root resolution
    schemas.py         Pydantic domain models
    state.py           TravelState (LangGraph state)
    tracing.py         LangSmith run-type classification
    http_logging.py    safe application-level HTTP logging
    flights.py / hotels.py / places.py / weather.py   deterministic parsing + scoring
    selection.py       deterministic candidate building/validation
    itinerary.py       itinerary validation + finalization
frontend/              React + TypeScript (Vite) SPA: API client, trip form/results, history
tests/                 unit tests (mocked; no real external API calls)
scripts/               per-component and end-to-end smoke tests (real API calls)
alembic/               migrations (env.py + versions/0001_create_trips.py)
docs/architecture.svg  architecture diagram
.github/workflows/ci.yml
```

Before creating files/directories, inspect the existing structure. Do not reorganize the
project or over-fragment modules without a concrete reason.

## API contracts

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Liveness probe → `{"status": "ok"}` |
| `POST` | `/api/v1/auth/access` | Exchange the shared password for a signed 24h Bearer JWT |
| `POST` | `/api/v1/trips` | Plan a trip from a `TravelRequest` → `TripRecord` (`id` + `plan`) |
| `POST` | `/api/v1/trips/stream` | Same body; streams planning progress as SSE |
| `GET` | `/api/v1/trips` | List the client's saved trips, newest first |
| `GET` | `/api/v1/trips/{id}` | Retrieve a saved trip (with its full plan) |
| `POST` | `/api/v1/trips/{id}/hotel` | Select a saved hotel by its `id`; updates and persists the plan |
| `DELETE` | `/api/v1/trips/{id}` | Delete a saved trip |
| `GET` | `/api/v1/places/cities` | City/town autocomplete via Geoapify → list of city suggestions |

- `POST /api/v1/trips` runs the whole workflow synchronously (tens of seconds to minutes)
  and returns `200` `TripRecord` (`id` + `plan`). The stored record's `id` is the persisted
  trip id (usable with the history and hotel-selection endpoints); when persistence is not
  configured the record carries `id: null` (planning still succeeds). Provider/planning
  failure → `502` with a generic
  `{"detail": "Travel planning failed. Please try again later."}`; body validation → `422`.
  API calls fail fast; smoke scripts can take ~4–5 minutes.
- `GET /api/v1/places/cities` takes a required `text` query parameter and an optional
  `limit` (1–5, default `5`; out-of-range → `422`). It calls Geoapify Autocomplete with
  `type=city` using the server-side key, so provider street addresses and POIs are never
  returned. Each suggestion has only `name`, `country`, `country_code`, `latitude` and
  `longitude`. Queries shorter than 2 characters and empty provider results return `[]`
  without contacting the provider; a provider failure → generic `502`.
- `POST /api/v1/trips/stream` emits SSE `progress` (`{stage, status, message}`), then a
  `completed` (`{plan, trip_id}`) or `error` (`{message}`) event, with a `: keep-alive`
  comment roughly every 15s. Stages: `initializing`, `transport`, `destination`,
  `hotel_selection`, `itinerary`, `finalizing`, `notification`. `trip_id` is the persisted
  trip's id, or `null` when persistence is not configured.
- CORS: origins from `CORS_ALLOW_ORIGINS` (comma-separated; default
  `http://localhost:5173`); methods `GET, POST, OPTIONS`; headers `Content-Type`,
  `Authorization` (needed for the Bearer token), `X-Client-ID`; credentials disabled.
- Persistence: `POST /api/v1/trips` stores the generated plan (JSONB) once per successful
  generation for the client and returns the saved `TripRecord`; the streaming endpoint
  persists once on success and reports the id in its `completed` event. The client is
  identified by a required `X-Client-ID` UUID header (also required on the history
  endpoints), and reads/deletes are always scoped by both trip id and client id, so a
  missing/other client's trip is `404`. List is newest first. When `DATABASE_URL` is
  unset, trip history endpoints return `503` (generic `"Trip history is unavailable."`)
  and planning still works (persistence is skipped; the created record carries
  `id: null` and the stream's `trip_id` is `null`). Apply schema with
  `uv run alembic upgrade head`.
- `POST /api/v1/trips/{id}/hotel` takes `{"hotel_id": "<HotelOption.id>"}` and re-selects
  that saved hotel without rerunning LangGraph or contacting any provider: it updates
  `selected_hotel`, recomputes `estimated_total_cost` from the selected flight + chosen
  hotel, refreshes the budget-overrun note, and persists the updated `TravelPlan`. The
  original hotel ranking is preserved — `hotel_options` and `hotel_categories` are left
  exactly as generated (not reordered, rebuilt or reranked), so the selected hotel keeps
  its existing position. `ai_recommended_hotel` is left untouched, so the recommendation
  never follows the selection. Scoped to
  `X-Client-ID` (another client's or a missing trip → `404`); an unknown hotel id → `404`;
  no persistence configured → `503`. Returns the updated `TripRecord`.
- Access control: every `/api/v1` endpoint except `POST /api/v1/auth/access`
  requires `Authorization: Bearer <token>`. Callers exchange `APP_ACCESS_PASSWORD`
  at that endpoint for a 24-hour JWT signed with `APP_ACCESS_TOKEN_SECRET` (HS256);
  the password is compared in constant time. Missing, invalid, or expired tokens and
  invalid passwords → `401` (with `WWW-Authenticate: Bearer`); `/health` and the
  access endpoint stay public. The scheme is stateless — no users, sessions, or
  database — and the secret is never hardcoded (`api/auth.py`).

### `TravelRequest` fields

`origin`, `destination` (non-empty, different), `departure_date`, `return_date`
(`return_date > departure_date`, max 90 days), `adults` (≥1), optional `children_ages`
(each 0–17), `total_budget` (>0 or null), `currency` (`^[A-Z]{3}$`, default `EUR`),
`interests`, `travel_pace` (`relaxed`/`moderate`/`packed`), `hotel_preferences`,
`additional_notes`, `telegram_chat_id` (optional; omit to skip
notification).

### `TravelPlan` response

`request`, `flight_options`, `hotel_options`, `hotel_categories`, `weather`, `places`,
`itinerary`, `estimated_total_cost`, `currency`, `selected_flight`, `selected_hotel`,
`ai_recommended_hotel`, `notes`. Lists may be empty/partial depending on what providers
returned. `hotel_categories` is a `Budget`/`Comfort`/`Premium` grouping of the same
`hotel_options` objects (all three keys always present; ranked by quality within each,
capped to `MAX_HOTELS_PER_CATEGORY` (5) for display while always keeping the selected and
AI-recommended hotel visible). `ai_recommended_hotel` records the generation-time
recommendation and does not change when `selected_hotel` is re-selected.

- Round trips live on one `FlightOption` via `return_*` fields; outbound-only options are
  never presented as complete round trips.
- Hotel prices carry the provider's currency, or `currency: null` when it cannot be
  established reliably; `images` holds only verified absolute URLs. Each `HotelOption`
  also carries a stable, content-derived `id` (assigned automatically) used to re-select
  a saved hotel.
- `estimated_total_cost` = selected flight + selected hotel; `null` when either price is
  missing or not both in the requested currency (no conversion). `notes` explains why.

## External services

- **OpenRouter** — the single LLM provider for all four agents, via an OpenAI-compatible
  `ChatOpenAI` client (model from `OPEN_ROUTER_MODEL`, default `deepseek/deepseek-v4.1-flash`). There
  is no fallback provider. Rate limits/quotas apply; throttling degrades a branch to a
  partial result with a note rather than failing the whole plan.
- **SerpApi** — Google Flights and Google Hotels only. Do **not** use it for attractions or
  restaurants. Small monthly free quota; avoid unnecessary requests.
- **Geoapify** — geocoding, place search (attractions/sights/museums/galleries/restaurants),
  and airports. Category identifiers come from the allowlist in
  `integrations/geoapify/categories.py`; **never let arbitrary LLM categories reach the
  API** — reject unsupported categories before any HTTP request. Only root categories are
  listed (no parent/child overlap). Airports use a fixed 100 km radius and an explicit
  50-result Geoapify page, capped at 10 IATA codes.
- **OpenRouteService** — walking directions and distance matrices for itinerary grouping
  and validation; prefer a distance matrix over many single-route calls.
- **Infoplaza** — daily weather forecasts (Weather Forecast API) for the Travel Conditions
  MCP server only, using `INFOPLAZA_API_KEY` (sent as `X-API-Key`). The forecast always
  starts from now and the daily horizon maxes out at 15 days; never claim coverage outside
  it (`forecast_available: false` instead).
- **Telegram Bot API** — delivers the completed plan (split by message length). One
  notification per request; the token is server-side only.
- **LangSmith** — optional tracing, classified via `TRACING_RUN_TYPE`.

Provider clients live under `src/travel_agent/integrations/`.

## Environment variables

Configuration is loaded from `.env` (pydantic-settings); `.env.example` is the source of
truth for names. Never commit `.env` or secrets.

| Variable | Required | Purpose |
|---|---|---|
| `OPEN_ROUTER_API_KEY` | Yes | OpenRouter key; the single LLM provider for all agents |
| `OPEN_ROUTER_MODEL` | No | Model name (default `deepseek/deepseek-v4.1-flash`) |
| `OPEN_ROUTER_BASE_URL` | No | OpenRouter endpoint (default `https://openrouter.ai/api/v1`) |
| `SERPAPI_API_KEY` | Yes | Flights and hotels |
| `GEOAPIFY_API_KEY` | Yes | Geocoding, places, airports |
| `OPENROUTESERVICE_API_KEY` | Yes | Directions and distance matrices |
| `INFOPLAZA_API_KEY` | Yes | Infoplaza weather forecast (Travel Conditions MCP server only; sent as `X-API-Key`) |
| `TELEGRAM_BOT_TOKEN` | Yes | Telegram bot token (server-side only) |
| `TELEGRAM_CHAT_ID` | No | Default chat for scripts/server runs only; **not** an API fallback |
| `CORS_ALLOW_ORIGINS` | No | Comma-separated browser origins (default `http://localhost:5173`) |
| `APP_ACCESS_PASSWORD` | Yes | Shared password exchanged for an access token at `POST /api/v1/auth/access` |
| `APP_ACCESS_TOKEN_SECRET` | Yes | Server-side secret signing the 24h access JWT (never expose or commit) |
| `DATABASE_URL` | No | Neon PostgreSQL DSN (pooled string supported). Enables saved-trip persistence; unset → history endpoints `503` |
| `LANGSMITH_TRACING` | No | Enable LangSmith tracing (`true`/`false`) |
| `LANGSMITH_API_KEY` | No | LangSmith key (when tracing) |
| `LANGSMITH_PROJECT` | No | LangSmith project (when tracing) |
| `TRACING_RUN_TYPE` | No | `prod`/`smoke`/`pytest`; written only as `run_type` metadata. Set `prod` on Render; smoke scripts force `smoke`, tests force `pytest`; invalid value raises |

## Development commands

```bash
uv sync                                  # install/update deps from uv.lock
cp .env.example .env                     # then fill in real values
uv run alembic upgrade head              # apply DB schema (needs DATABASE_URL)
uv run uvicorn travel_agent.main:app --reload   # http://127.0.0.1:8000
```

Component and end-to-end smoke tests (real API calls, consume quota):

```bash
uv run python scripts/travel_workflow_smoke_test.py
# plus transport_agent_smoke_test.py, destination_agent_smoke_test.py,
# itinerary_agent_smoke_test.py, and per-MCP-server scripts under scripts/
```

Deployment (see README "Deploying on Render"): Render Web Service, build with
`uv sync --frozen`, start `uv run uvicorn travel_agent.main:app --host 0.0.0.0 --port $PORT`,
health check `/health`. Set `TRACING_RUN_TYPE=prod` and `DATABASE_URL` (Neon) for trip
history, then apply migrations with `uv run alembic upgrade head`. `langgraph-checkpoint-postgres`
is declared but **not attached** to the graph, so workflow checkpoints still require no
database; `DATABASE_URL` is used only for saved-trip persistence.

## Testing and quality

```bash
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
```

- Tests use **mocks for all external APIs** and make no real network calls; they set the
  tracing run type to `pytest`.
- `pytest` config: `testpaths = ["tests"]`, `pythonpath = ["src"]`.
- Cover domain validation, integration clients, MCP tools/lifecycle, agent structured
  outputs, the LangGraph workflow, itinerary validation/correction, and error/edge cases.
- Add tests for new functionality and regressions. Run the full suite and Ruff after
  meaningful changes. CI (`.github/workflows/ci.yml`) runs `uv sync --frozen`,
  `uv run pytest -q`, and `uv run ruff check src tests`; no secrets required.

## Implementation constraints and decisions

Working rules:

1. Inspect the existing implementation and tests before modifying; understand the full data
   flow first. Do not assume a planned feature is implemented.
2. Reuse existing clients, models, and helpers; prefer small, focused changes over broad
   refactors. Do not duplicate existing functionality.
3. Do not introduce dependencies without a clear reason; do not change public API or MCP
   contracts unnecessarily; preserve existing behavior unless explicitly requested.
4. Modify only what is necessary; do not implement unrequested features.

LLM safety:

- LLMs are **not** trusted configuration. Validate tool arguments before calling external
  APIs; use explicit allowlists for restricted values (e.g. Geoapify categories, currency
  codes); validate structured outputs.
- Do not trust LLM-generated coordinates, prices, provider identifiers, opening hours, or
  categories without verification; prefer deterministic application logic for calculations
  and validation, not prompts alone.

Domain and money:

- Pydantic v2 models in `schemas.py` are the domain source of truth. Use `Decimal` for
  monetary values; validate dates, currencies (`^[A-Z]{3}$`), coordinates, durations, and
  ratings. Extend existing models instead of duplicating.
- Max trip duration is **90 calendar days**.
- Budget is a hard ceiling for selection; leaving budget unspent is never penalised, and
  over-budget options are only ever surfaced as display alternatives, never selected when
  an affordable option exists.
- No cross-currency totalling; no fabricated data (missing returns, unverified
  coordinates, missing routes/forecasts are surfaced as notes or omitted).

Error handling:

- Distinguish invalid requests from provider errors and empty results; do not treat every
  HTTP 400 as empty. Preserve diagnostics without exposing secrets; avoid repeating
  identical failed requests; handle partial results gracefully (a plan is returned whenever
  a usable result can be assembled; the API only returns `502` when none can).

Logging and security:

- Never commit `.env`/credentials; keep secrets in environment variables.
- Do not log full URLs/query params, auth headers, or request/response bodies; keep
  `httpx`/`httpcore` logging disabled; log concise method/path/status/duration only; ensure
  tracebacks do not expose credentials.

## State (`TravelState`)

TypedDict in `state.py`. Fields: `request`, `flight_options`, `hotel_options`,
`selected_flight`, `selected_hotel`, `places`, `weather`, `itinerary`,
`estimated_total_cost`, `notes`, `errors`, `final_plan`, `status`
(`pending`/`searching`/`planning`/`completed`/`failed`).

Parallel multi-writer list fields (`flight_options`, `places`, `notes`, `errors`) use an
`operator.add` reducer (accumulate). `hotel_options` uses **replacement** semantics so
`rank_hotels` can reorder without duplicating. Be careful when changing reducers.

## Known limitations

- Planning is synchronous and long-running; there is no background job/queue.
- Workflow (LangGraph) state is not persisted (no checkpointer attached); only completed
  `TravelPlan`s are saved, as rows in the `trips` table when `DATABASE_URL` is configured.
- Flight search performs one return-flight continuation, so a round-trip search typically
  yields one complete option; outbound-only results are not shown as complete round trips.
- Free-tier providers (OpenRouter, SerpApi, Geoapify, OpenRouteService, Render) impose limits;
  confirm current quotas in each provider's dashboard.
- `pyproject.toml`'s `ai-travel-planner` console entry point targets a module
  (`ai_travel_planner`) that does not exist; run the app with `uvicorn` as above.
