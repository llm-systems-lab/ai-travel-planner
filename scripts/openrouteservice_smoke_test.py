import asyncio
import json

from travel_agent.integrations.openrouteservice.client import (
    OpenRouteServiceClient,
)

WARSAW_POINTS = [
    [21.0122, 52.2297],  # Centrum
    [21.0067, 52.2319],  # Palace of Culture area
]


async def main() -> None:
    try:
        async with OpenRouteServiceClient() as client:
            print("=== OpenRouteService: Directions ===")

            directions = await client.get_directions(
                coordinates=[WARSAW_POINTS[0], WARSAW_POINTS[1]],
                profile="driving-car",
            )

            summary = directions["routes"][0]["summary"]

            print(f"Distance: {summary['distance'] / 1000:.2f} km")
            print(f"Duration: {summary['duration'] / 60:.1f} minutes")

            print("\n=== OpenRouteService: Distance Matrix ===")

            matrix = await client.get_distance_matrix(
                locations=[WARSAW_POINTS[0], WARSAW_POINTS[1]],
                profile="driving-car",
            )

            print("Distance matrix (km):")
            print(
                json.dumps(
                    [
                        [round(value / 1000, 2) for value in row]
                        for row in matrix["distances"]
                    ],
                    indent=2,
                )
            )

            print("\nDuration matrix (minutes):")
            print(
                json.dumps(
                    [
                        [round(value / 60, 1) for value in row]
                        for row in matrix["durations"]
                    ],
                    indent=2,
                )
            )

    except Exception as exc:
        print(f"OpenRouteService smoke test failed: {exc}")
        raise


if __name__ == "__main__":
    asyncio.run(main())
