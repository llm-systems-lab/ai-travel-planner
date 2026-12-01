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
            arrival_id="BQH,LYX,LCY,STN,SEN,CBG,ORM",
            outbound_date="2026-12-15",
            return_date="2026-12-18",
            type=1,
            adults=1,
            currency="EUR",
        )

        print("Response keys:", list(result.keys()))
        print("Search metadata:", result.get("search_metadata"))
        print("Search parameters:", result.get("search_parameters"))

        flights = result.get("best_flights", [])
        print(f"Found {len(flights)} best flight option(s).")

        if flights:
            print("First option:", flights[0])


if __name__ == "__main__":
    asyncio.run(main())
