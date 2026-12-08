"""Persistence, client-isolation and history-endpoint tests.

These run the real SQLAlchemy repository against an in-memory SQLite database
(via aiosqlite), so no PostgreSQL server or network access is required. Trip
generation is a fake graph; the LLM workflow is never invoked.
"""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from travel_agent.api.routes import get_graph
from travel_agent.db.base import Base
from travel_agent.db.dependencies import get_trip_repository
from travel_agent.db.models import Trip
from travel_agent.db.repository import TripRepository
from travel_agent.main import app
from travel_agent.schemas import (
    FlightOption,
    HotelOption,
    TravelPlan,
    TravelRequest,
    WeatherForecast,
)

CLIENT_A = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
CLIENT_B = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"


def request_payload() -> dict[str, Any]:
    return {
        "origin": "Warsaw, Poland",
        "destination": "London, United Kingdom",
        "departure_date": "2026-12-15",
        "return_date": "2026-12-18",
        "adults": 1,
    }


def _plan() -> TravelPlan:
    request = TravelRequest.model_validate(request_payload())
    return TravelPlan(request=request, currency="EUR", notes=["ok"])


def _selectable_plan() -> tuple[TravelPlan, FlightOption, HotelOption, HotelOption]:
    """A saved plan with a flight and two selectable hotels (budget 1000 EUR)."""
    request = TravelRequest.model_validate(
        {**request_payload(), "total_budget": 1000, "currency": "EUR"}
    )
    flight = FlightOption(
        airline="LOT",
        flight_number="LO 1",
        departure_airport="WAW",
        arrival_airport="LHR",
        departure_at=datetime(2026, 12, 15, 8, 0),
        arrival_at=datetime(2026, 12, 15, 11, 0),
        duration_minutes=180,
        stops=0,
        price=Decimal("200"),
        currency="EUR",
    )
    first = HotelOption(
        name="Budget Inn",
        currency="EUR",
        check_in_date=date(2026, 12, 15),
        check_out_date=date(2026, 12, 18),
        price_total=Decimal("300"),
        rating=3.0,
    )
    second = HotelOption(
        name="Grand Hotel",
        currency="EUR",
        check_in_date=date(2026, 12, 15),
        check_out_date=date(2026, 12, 18),
        price_total=Decimal("900"),
        rating=5.0,
        hotel_class=5,
        review_count=2000,
    )
    plan = TravelPlan(
        request=request,
        flight_options=[flight],
        hotel_options=[first, second],
        hotel_categories={"Budget": [first], "Comfort": [], "Premium": [second]},
        selected_flight=flight,
        selected_hotel=first,
        estimated_total_cost=Decimal("500"),
        currency="EUR",
        notes=["ok"],
    )
    return plan, flight, first, second


class FakeGraph:
    """Minimal stand-in for the compiled LangGraph workflow."""

    def __init__(self, result: dict[str, Any]) -> None:
        self._result = result

    async def ainvoke(
        self, state: dict[str, Any], config: Any = None
    ) -> dict[str, Any]:
        return self._result


@pytest_asyncio.fixture
async def session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """An in-memory SQLite database with the schema created."""
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def client(
    session_factory: async_sessionmaker[AsyncSession],
    configured_access: Any,
    auth_headers: dict[str, str],
) -> AsyncIterator[AsyncClient]:
    app.dependency_overrides[get_trip_repository] = lambda: TripRepository(
        session_factory
    )
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http:
        http.headers.update(auth_headers)
        yield http
    app.dependency_overrides.clear()


async def _seed(
    factory: async_sessionmaker[AsyncSession],
    *,
    client_id: str,
    origin: str,
    created_at: datetime,
    plan: TravelPlan | None = None,
) -> Trip:
    trip = Trip(
        client_id=UUID(client_id),
        origin=origin,
        destination="London, United Kingdom",
        departure_date=date(2026, 12, 15),
        return_date=date(2026, 12, 18),
        plan=(plan or _plan()).model_dump(mode="json"),
        created_at=created_at,
    )
    async with factory() as session:
        session.add(trip)
        await session.commit()
        await session.refresh(trip)
    return trip


# --- persistence -------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_trip_persists_and_lists(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    app.dependency_overrides[get_graph] = lambda: FakeGraph({"final_plan": _plan()})

    response = await client.post(
        "/api/v1/trips", json=request_payload(), headers={"X-Client-ID": CLIENT_A}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["plan"]["currency"] == "EUR"

    async with session_factory() as session:
        rows = (await session.execute(select(Trip))).scalars().all()
    assert len(rows) == 1
    assert str(rows[0].client_id) == CLIENT_A
    assert rows[0].origin == "Warsaw, Poland"
    assert rows[0].plan["currency"] == "EUR"
    # The response is the saved trip record: its id matches the stored row.
    assert body["id"] == str(rows[0].id)
    assert body["plan"]["request"]["origin"] == "Warsaw, Poland"

    listing = await client.get("/api/v1/trips", headers={"X-Client-ID": CLIENT_A})
    assert listing.status_code == 200
    items = listing.json()
    assert [item["origin"] for item in items] == ["Warsaw, Poland"]
    assert items[0]["id"] == str(rows[0].id)
    assert "plan" not in items[0]
    assert items[0]["adults"] == 1
    assert items[0]["children_ages"] == []
    assert items[0]["currency"] == "EUR"
    assert items[0]["estimated_total_cost"] is None
    assert items[0]["destination_latitude"] is None


@pytest.mark.asyncio
async def test_list_summary_includes_plan_details_and_coordinates(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    request = TravelRequest.model_validate(
        {**request_payload(), "adults": 2, "children_ages": [5, 8], "currency": "USD"}
    )
    plan = TravelPlan(
        request=request,
        currency="USD",
        estimated_total_cost=Decimal("1234.56"),
        weather=WeatherForecast(
            latitude=41.9028,
            longitude=12.4964,
            timezone="Europe/Rome",
            forecast_available=True,
            days=[],
        ),
    )
    await _seed(
        session_factory,
        client_id=CLIENT_A,
        origin="Warsaw, Poland",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        plan=plan,
    )

    response = await client.get("/api/v1/trips", headers={"X-Client-ID": CLIENT_A})

    assert response.status_code == 200
    item = response.json()[0]
    assert item["adults"] == 2
    assert item["children_ages"] == [5, 8]
    assert item["estimated_total_cost"] == "1234.56"
    assert item["currency"] == "USD"
    assert item["destination_latitude"] == 41.9028
    assert item["destination_longitude"] == 12.4964


# --- client isolation and ordering ------------------------------------------


@pytest.mark.asyncio
async def test_list_is_scoped_to_client_newest_first(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    await _seed(session_factory, client_id=CLIENT_A, origin="Older", created_at=now)
    await _seed(
        session_factory,
        client_id=CLIENT_A,
        origin="Newer",
        created_at=now + timedelta(hours=1),
    )
    await _seed(
        session_factory, client_id=CLIENT_B, origin="Other client", created_at=now
    )

    response = await client.get("/api/v1/trips", headers={"X-Client-ID": CLIENT_A})

    assert response.status_code == 200
    assert [item["origin"] for item in response.json()] == ["Newer", "Older"]


@pytest.mark.asyncio
async def test_get_trip_is_scoped_to_client(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    trip = await _seed(
        session_factory,
        client_id=CLIENT_A,
        origin="Warsaw, Poland",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )

    owner = await client.get(
        f"/api/v1/trips/{trip.id}", headers={"X-Client-ID": CLIENT_A}
    )
    assert owner.status_code == 200
    body = owner.json()
    assert body["origin"] == "Warsaw, Poland"
    assert body["plan"]["currency"] == "EUR"

    other = await client.get(
        f"/api/v1/trips/{trip.id}", headers={"X-Client-ID": CLIENT_B}
    )
    assert other.status_code == 404


@pytest.mark.asyncio
async def test_get_trip_tolerates_legacy_unsupported_currency(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    plan = _plan()
    legacy = plan.model_copy(
        update={"request": plan.request.model_copy(update={"currency": "NGN"})}
    )
    trip = await _seed(
        session_factory,
        client_id=CLIENT_A,
        origin="Warsaw, Poland",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        plan=legacy,
    )

    response = await client.get(
        f"/api/v1/trips/{trip.id}", headers={"X-Client-ID": CLIENT_A}
    )

    assert response.status_code == 200
    assert response.json()["plan"]["request"]["currency"] == "NGN"


# --- delete ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_delete_is_scoped_to_client(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    trip = await _seed(
        session_factory,
        client_id=CLIENT_A,
        origin="Warsaw, Poland",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )

    forbidden = await client.delete(
        f"/api/v1/trips/{trip.id}", headers={"X-Client-ID": CLIENT_B}
    )
    assert forbidden.status_code == 404

    async with session_factory() as session:
        assert await session.get(Trip, trip.id) is not None

    owner = await client.delete(
        f"/api/v1/trips/{trip.id}", headers={"X-Client-ID": CLIENT_A}
    )
    assert owner.status_code == 204

    async with session_factory() as session:
        assert await session.get(Trip, trip.id) is None


@pytest.mark.asyncio
async def test_delete_missing_trip_returns_not_found(client: AsyncClient) -> None:
    response = await client.delete(
        "/api/v1/trips/00000000-0000-0000-0000-000000000000",
        headers={"X-Client-ID": CLIENT_A},
    )
    assert response.status_code == 404


# --- header validation -------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/api/v1/trips"),
        ("get", "/api/v1/trips"),
        ("get", "/api/v1/trips/00000000-0000-0000-0000-000000000000"),
        ("delete", "/api/v1/trips/00000000-0000-0000-0000-000000000000"),
    ],
)
async def test_client_id_header_is_required(
    client: AsyncClient, method: str, path: str
) -> None:
    response = await getattr(client, method)(path)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_client_id_header_must_be_a_uuid(client: AsyncClient) -> None:
    response = await client.get("/api/v1/trips", headers={"X-Client-ID": "not-a-uuid"})
    assert response.status_code == 422


# --- select a hotel for a saved trip -----------------------------------------


@pytest.mark.asyncio
async def test_select_hotel_updates_plan_and_persists(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    plan, _flight, first, second = _selectable_plan()
    trip = await _seed(
        session_factory,
        client_id=CLIENT_A,
        origin="Warsaw, Poland",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        plan=plan,
    )

    response = await client.post(
        f"/api/v1/trips/{trip.id}/hotel",
        json={"hotel_id": second.id},
        headers={"X-Client-ID": CLIENT_A},
    )

    assert response.status_code == 200
    plan_body = response.json()["plan"]
    assert plan_body["selected_hotel"]["id"] == second.id
    # The original hotel ranking and order are preserved: the new selection keeps
    # its existing position instead of moving to the front.
    assert [hotel["id"] for hotel in plan_body["hotel_options"]] == [
        first.id,
        second.id,
    ]
    # 200 flight + 900 hotel, over the 1000 budget by 100.
    assert plan_body["estimated_total_cost"] == "1100"
    assert any("over the requested budget" in note for note in plan_body["notes"])
    # Categories are left exactly as generated (not rebuilt or reranked).
    assert {
        category: [hotel["id"] for hotel in group]
        for category, group in plan_body["hotel_categories"].items()
    } == {
        "Budget": [first.id],
        "Comfort": [],
        "Premium": [second.id],
    }

    async with session_factory() as session:
        row = await session.get(Trip, trip.id)
    assert row.plan["selected_hotel"]["id"] == second.id
    assert row.plan["estimated_total_cost"] == "1100"


@pytest.mark.asyncio
async def test_select_hotel_keeps_ai_recommendation(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    plan, _flight, first, second = _selectable_plan()
    plan = plan.model_copy(update={"ai_recommended_hotel": first})
    trip = await _seed(
        session_factory,
        client_id=CLIENT_A,
        origin="Warsaw, Poland",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        plan=plan,
    )

    response = await client.post(
        f"/api/v1/trips/{trip.id}/hotel",
        json={"hotel_id": second.id},
        headers={"X-Client-ID": CLIENT_A},
    )

    assert response.status_code == 200
    body = response.json()["plan"]
    # The user's selection moves to the new hotel; the AI recommendation is
    # fixed and never follows it.
    assert body["selected_hotel"]["id"] == second.id
    assert body["ai_recommended_hotel"]["id"] == first.id


@pytest.mark.asyncio
async def test_select_hotel_unknown_id_returns_not_found(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    plan, _flight, first, _second = _selectable_plan()
    trip = await _seed(
        session_factory,
        client_id=CLIENT_A,
        origin="Warsaw, Poland",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        plan=plan,
    )

    response = await client.post(
        f"/api/v1/trips/{trip.id}/hotel",
        json={"hotel_id": "not-a-saved-hotel"},
        headers={"X-Client-ID": CLIENT_A},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Hotel not found in this trip."
    async with session_factory() as session:
        row = await session.get(Trip, trip.id)
    assert row.plan["selected_hotel"]["id"] == first.id


@pytest.mark.asyncio
async def test_select_hotel_missing_trip_returns_not_found(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/trips/00000000-0000-0000-0000-000000000000/hotel",
        json={"hotel_id": "anything"},
        headers={"X-Client-ID": CLIENT_A},
    )
    assert response.status_code == 404
    assert response.json()["detail"] == "Trip not found."


@pytest.mark.asyncio
async def test_select_hotel_is_scoped_to_client(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    plan, _flight, first, second = _selectable_plan()
    trip = await _seed(
        session_factory,
        client_id=CLIENT_A,
        origin="Warsaw, Poland",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        plan=plan,
    )

    response = await client.post(
        f"/api/v1/trips/{trip.id}/hotel",
        json={"hotel_id": second.id},
        headers={"X-Client-ID": CLIENT_B},
    )

    assert response.status_code == 404
    async with session_factory() as session:
        row = await session.get(Trip, trip.id)
    # Another client cannot change the owner's selection.
    assert row.plan["selected_hotel"]["id"] == first.id


# --- access control ----------------------------------------------------------


@pytest.mark.asyncio
async def test_history_requires_access_token() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http:
        response = await http.get("/api/v1/trips", headers={"X-Client-ID": CLIENT_A})
    assert response.status_code == 401
