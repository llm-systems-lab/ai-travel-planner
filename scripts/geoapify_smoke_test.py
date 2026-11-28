import asyncio
import json

from travel_agent.integrations.geoapify.client import GeoapifyClient


async def main() -> None:
    async with GeoapifyClient() as client:
        # 1. Geocoding
        geocode_result = await client.geocode("Eiffel Tower, Paris")

        print("\n=== GEOCODING ===")
        print(json.dumps(geocode_result, indent=2, ensure_ascii=False))

        # Extract coordinates from the first result.
        feature = geocode_result["features"][0]
        longitude, latitude = feature["geometry"]["coordinates"]

        # 2. Search nearby attractions
        places_result = await client.search_places(
            latitude=latitude,
            longitude=longitude,
            categories="tourism.attraction",
            radius=3000,
        )

        print("\n=== NEARBY ATTRACTIONS ===")
        print(json.dumps(places_result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
