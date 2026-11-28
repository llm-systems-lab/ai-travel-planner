"""Manual smoke test for the SerpApi integration.

Makes real, billable API calls and requires ``SERPAPI_API_KEY`` to be set.
Run with: ``uv run python scripts/serpapi_smoke_test.py``
"""

import asyncio

from travel_agent.integrations.serpapi.client import SerpApiClient


async def main() -> None:
    async with SerpApiClient() as client:
        result = await client.search_flights(
            departure_id="WAW",
            arrival_id="LHR",
            outbound_date="2026-12-15",
            type=2,
            adults=1,
            currency="PLN",
        )

        flights = result.get("best_flights", [])
        print(f"Found {len(flights)} flight option(s).")
        if flights:
            print(f"First option price: {flights[0].get('price')}")


if __name__ == "__main__":
    asyncio.run(main())
