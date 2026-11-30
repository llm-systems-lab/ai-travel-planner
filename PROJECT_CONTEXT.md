# Travel Planning Agent — Project Context

## 1. Project Overview

Travel Planning Agent is an AI-powered travel planning backend.

It accepts a structured travel request, researches available travel options and destination information, creates a multi-day itinerary, estimates costs where possible, and sends the completed travel plan to the user through Telegram.

The project is designed to demonstrate practical Applied AI / LLM Engineering skills:

- Multi-agent orchestration with LangGraph.
- Tool calling with LLMs.
- Model Context Protocol (MCP) servers and clients.
- Integration with external APIs.
- Structured LLM outputs using Pydantic.
- Async Python application architecture.
- Validation and error handling.
- Automated testing.

This is a backend project. **Do not introduce a frontend or chatbot UI.**

The API is exposed through FastAPI and documented through Swagger UI (`/docs`).

## 2. Main Technology Stack

| Technology | Purpose |
|---|---|
| Python | Main programming language |
| uv | Dependency and environment management |
| FastAPI | REST API |
| Pydantic v2 | Domain models and validation |
| Pydantic Settings | Environment configuration |
| LangChain | LLM integration and agent creation |
| LangGraph | Agent orchestration and workflow |
| Google Gemini | LLM provider |
| MCP Python SDK | MCP servers and clients |
| httpx | Async HTTP requests |
| PostgreSQL | Planned persistent graph checkpoint storage |
| pytest | Automated tests |
| pytest-asyncio | Async tests |
| Ruff | Linting and formatting |

The current Gemini model is configured through `GEMINI_MODEL` in environment settings. Do not hardcode a model name.

## 3. Architecture

The application consists of an orchestrator, three agents, MCP clients, MCP servers, external API integrations, and a notification integration.

### Agents

**1. Transport Agent**

Responsible for researching:
- Flights.
- Hotels.

Uses the Travel Search MCP Server, backed by SerpApi.

**2. Destination Agent**

Responsible for researching:
- Attractions.
- Museums.
- Restaurants.
- Destination-related places.
- Weather information.

Uses:
- Travel Discovery MCP Server.
- Travel Conditions MCP Server.

The agent must consider the user's interests when selecting places.

**3. Itinerary Agent**

Responsible for:
- Creating a multi-day itinerary.
- Distributing activities across trip dates.
- Grouping activities geographically.
- Respecting travel pace and user interests.
- Avoiding schedule overlaps.
- Considering flight arrival and departure times.
- Using geographical information to estimate travel between activities.

It should not invent coordinates, prices, opening hours, or other factual information.

### Orchestrator

The Travel Coordinator is implemented with LangGraph.

Its responsibilities:
- Initialize workflow state.
- Execute Transport Agent and Destination Agent in parallel.
- Rank hotel options.
- Execute Itinerary Agent after research is complete.
- Finalize and validate the travel plan.
- Send the final plan through Telegram when appropriate.

The orchestrator controls the workflow. It is not another LLM agent.

### Workflow

```text
START
  |
initialize
  |
  +----------------------+
  |                      |
Transport Agent    Destination Agent
  |                      |
  +----------+-----------+
             |
        rank_hotels
             |
       Itinerary Agent
             |
       finalize_plan
             |
      Is plan usable?
         /       \
       Yes        No
        |          |
    notify_user   END
        |
       END
```

## 4. MCP Architecture

MCP servers expose tools to agents. They are tool providers, not agents.

The project currently has five MCP servers:

| MCP Server | Responsibilities |
|---|---|
| Travel Search | Flights and hotels |
| Travel Discovery | Geocoding, attractions, restaurants, places |
| Travel Geography | Directions and distance matrices |
| Travel Conditions | Weather forecasts |
| Travel Notification | Telegram notifications |

The application uses the MCP Python SDK and LangChain's built-in MCP integration.

Current import:

```python
from langchain.mcp import MCPAdapter
```

Do not replace this with `langchain-mcp-adapters` without first checking dependency compatibility and the existing implementation.

MCP servers currently run as separate subprocesses using stdio transport.

The MCP client manages server sessions and subprocess lifecycle.

Important:
- Keep MCP protocol output on stdout.
- Send server logs and debugging information to stderr.
- Reuse shared API clients through MCP server lifespan where appropriate.
- Properly close sessions, transports, and HTTP clients.

## 5. External API Integrations

### SerpApi

Used for:
- Google Flights.
- Google Hotels.

Do not use SerpApi for attractions or restaurants.

SerpApi has a limited monthly free quota, so avoid unnecessary requests.

### Geoapify

Used for:
- Geocoding.
- Attractions.
- Museums.
- Restaurants.
- Other points of interest.

Geoapify category identifiers must be valid according to its API documentation.

**Never allow arbitrary LLM-generated category identifiers to reach Geoapify without application-level validation.**

The application should maintain an explicit allowlist of supported categories.

The valid museum category is:

```python
"entertainment.museum"
```

The previously encountered invalid category was:

```python
"entertainment.culture.museum"
```

Reject unsupported categories before making an external HTTP request.

### OpenRouteService

Used for:
- Directions.
- Distance matrices.
- Travel duration and distance calculations.

Use it to support geographical grouping and itinerary validation.

Avoid unnecessary individual route requests when a distance matrix can solve the problem.

### Open-Meteo

Used for weather forecasts.

It does not require an API key.

Be aware of forecast horizon limitations. Do not claim weather data is available for dates outside the provider's supported forecast range.

### Google Gemini

The LLM provider for all agents.

Gemini is accessed through LangChain.

Model configuration must come from application settings.

### Telegram Bot API

Used to deliver the completed travel plan.

The project does not make bookings or payments.

The user follows external links to book flights and hotels.

## 6. Domain Models

Domain models are defined using Pydantic v2.

Main models include:

- `TravelRequest`
- `FlightOption`
- `HotelOption`
- `Place`
- `WeatherForecast`
- `DailyWeather`
- `ItineraryActivity`
- `ItineraryDay`
- `TravelPlan`

`TravelRequest` includes:
- Origin and destination.
- Departure and return dates.
- Number of adults.
- Children's ages.
- Total budget and currency.
- Interests.
- Travel pace.
- Hotel preferences.
- Transport preferences.
- Additional notes.

The current maximum trip duration is 90 calendar days.

Use `Decimal` for monetary values.

Validate dates, currencies, coordinates, durations, ratings, and other domain constraints.

Do not introduce duplicate models when an existing model can be extended appropriately.

## 7. LangGraph State

The graph uses `TravelState`, a TypedDict.

Important state fields:

- `request`
- `flight_options`
- `hotel_options`
- `places`
- `weather`
- `itinerary`
- `estimated_total_cost`
- `notes`
- `errors`
- `final_plan`
- `status`

List fields use reducers where accumulation is intended.

Scalar fields use replacement semantics.

Be careful when changing reducers: hotel ranking must replace/reorder hotel options rather than append duplicates.

## 8. Project Structure

The current source layout follows this general structure:

```text
src/travel_agent/
    agents/
    api/
    domain/
        models/
    integrations/
        serpapi/
        geoapify/
        openrouteservice/
        open_meteo/
        telegram/
    mcp_client/
    mcp_servers/
        travel_search/
        travel_discovery/
        travel_geography/
        travel_conditions/
        travel_notification/
    graph/
    config.py
    main.py

tests/
.env
.env.example
```

Before creating new files or directories, inspect the existing structure.

Do not reorganize the project without a concrete reason.

Avoid over-fragmentation: small related functions do not automatically need separate modules.

## 9. Development Rules

Follow these rules for all changes:

1. Inspect the existing implementation before modifying it.
2. Understand the complete data flow before changing behavior.
3. Reuse existing clients, models, helpers, and abstractions.
4. Prefer small, focused changes over broad refactoring.
5. Do not duplicate existing functionality.
6. Do not introduce new dependencies without a clear reason.
7. Do not change public API or MCP contracts unnecessarily.
8. Preserve existing behavior unless a change is explicitly requested.
9. Never invent external API fields, category identifiers, endpoints, or response structures.
10. Validate external API assumptions against official documentation when necessary.
11. Do not make real external API calls during automated tests.
12. Add tests for new functionality and regression cases.
13. Run the full test suite and Ruff after meaningful changes.

### Important LLM rules

LLMs are not trusted sources of application configuration.

- Validate tool arguments before passing them to external APIs.
- Use explicit allowlists for restricted values.
- Validate structured outputs.
- Do not trust LLM-generated coordinates, prices, or provider identifiers without verification.
- Do not rely exclusively on prompts to enforce application constraints.
- Prefer deterministic application logic for calculations and validation.

### Error handling

- Distinguish invalid requests from provider errors and empty search results.
- Do not treat every HTTP 400 as an empty result.
- Preserve useful diagnostic information without exposing secrets.
- Avoid repeating identical failed external API requests.
- Handle partial research results gracefully.

### Logging and security

- Never commit `.env` or API credentials.
- Keep secrets in environment variables.
- Do not log full request URLs or query parameters.
- Do not log authorization headers or request/response bodies.
- Disable DEBUG logging for `httpx` and `httpcore`.
- Use concise application-level HTTP logs containing method, endpoint path, status, and duration.
- Ensure exceptions and tracebacks do not expose credentials.

## 10. Testing and Quality

Run:

```bash
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
```

Tests should cover:
- Domain model validation.
- Integration client behavior.
- MCP tools and client lifecycle.
- Agent structured outputs.
- LangGraph workflow.
- Itinerary validation and correction.
- Error handling and edge cases.

Use mocks for external APIs in automated tests.

Do not consume real API quotas during tests.

## 11. Deployment Direction

Planned deployment:

- Render — application hosting.
- Neon — managed PostgreSQL.

PostgreSQL will support LangGraph checkpoint persistence.

The checkpointer is for graph state and workflow continuity. It does not replace a domain database if application data storage becomes necessary.

Do not implement deployment infrastructure unless explicitly requested.

## 12. Current Development Priorities

The project already has:
- External API clients.
- Five MCP servers.
- Pydantic domain models.
- TravelState.
- LangGraph orchestration.
- Three agents.
- Telegram notifications.
- Individual agent smoke tests.
- End-to-end workflow implementation.

Current focus:
- Improve destination relevance and museum discovery.
- Validate Geoapify categories before API requests.
- Ensure itinerary activities have reliable coordinates.
- Ensure OpenRouteService is actually used for route calculations.
- Improve itinerary quality and geographical grouping.
- Keep logging safe and useful.
- Preserve the existing working architecture.

Do not assume that a planned feature is already implemented. Inspect the current repository and tests before making changes.

## 13. How to Work on This Project

Before starting any task:

1. Read this document completely.
2. Inspect the relevant implementation and tests.
3. Identify the actual root cause before proposing changes.
4. Explain the planned changes briefly.
5. Modify only what is necessary.
6. Run relevant tests, then the full test suite and Ruff when appropriate.
7. Report exactly what changed and what was verified.

**Do not implement additional features that were not requested.**

**Do not make assumptions about the architecture when the answer can be found by inspecting the repository.**

**If something is unclear, investigate first rather than inventing a solution.**
