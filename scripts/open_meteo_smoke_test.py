import asyncio
import json

from travel_agent.integrations.open_meteo.client import OpenMeteoClient


async def main() -> None:
    try:
        async with OpenMeteoClient() as client:
            forecast = await client.get_forecast(
                latitude=48.8566,
                longitude=2.3522,
                forecast_days=7,
            )

        print("=== Open-Meteo: Paris Weather Forecast ===")
        print(f"Timezone: {forecast.get('timezone')}")
        print(f"Coordinates: {forecast.get('latitude')}, {forecast.get('longitude')}")

        daily = forecast["daily"]

        for index, date in enumerate(daily["time"]):
            print(f"\n{date}")
            print(f"  Weather code: {daily['weather_code'][index]}")
            print(
                f"  Temperature: "
                f"{daily['temperature_2m_min'][index]}°C - "
                f"{daily['temperature_2m_max'][index]}°C"
            )
            print(
                f"  Precipitation probability: "
                f"{daily['precipitation_probability_max'][index]}%"
            )
            print(f"  Precipitation: {daily['precipitation_sum'][index]} mm")
            print(f"  Maximum wind speed: {daily['wind_speed_10m_max'][index]} km/h")

    except Exception as exc:
        print(f"Open-Meteo smoke test failed: {exc}")
        raise


if __name__ == "__main__":
    asyncio.run(main())
