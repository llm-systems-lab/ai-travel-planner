import asyncio

from travel_agent.config import get_settings
from travel_agent.integrations.infoplaza.client import InfoplazaClient
from travel_agent.integrations.infoplaza.parsing import epoch_to_local_date


async def main() -> None:
    settings = get_settings()
    try:
        async with InfoplazaClient(api_key=settings.infoplaza_api_key) as client:
            forecast = await client.get_forecast(
                latitude=48.8566,
                longitude=2.3522,
                max_daily=7,
            )

        timezone = forecast.get("timezone") or ""
        print("=== Infoplaza: Paris Weather Forecast ===")
        print(f"Timezone: {timezone}")
        print(f"Coordinates: {forecast.get('latitude')}, {forecast.get('longitude')}")

        for entry in forecast.get("daily", []):
            day = epoch_to_local_date(entry.get("time"), timezone)
            print(f"\n{day}")
            print(f"  Condition: {entry.get('iconExtended') or entry.get('icon')}")
            print(
                f"  Temperature: "
                f"{entry.get('temperatureLow')}°C - "
                f"{entry.get('temperatureHigh')}°C"
            )
            print(
                f"  Precipitation probability: "
                f"{entry.get('precipProbability')}"
            )
            print(f"  Precipitation intensity: {entry.get('precipIntensity')} mm/h")
            print(f"  Maximum wind speed: {entry.get('windSpeed')} m/s")

    except Exception as exc:
        print(f"Infoplaza smoke test failed: {exc}")
        raise


if __name__ == "__main__":
    asyncio.run(main())
