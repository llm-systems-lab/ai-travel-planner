import asyncio
import os

from travel_agent.agents.itinerary import create_itinerary_agent
from travel_agent.tracing import RUN_TYPE_ENV, run_config


async def main() -> None:
    os.environ[RUN_TYPE_ENV] = "smoke"
    agent = await create_itinerary_agent()

    prompt = """
    Create a realistic 3-day itinerary for London, United Kingdom.

    Travel dates: December 15-17, 2026.
    Arrival: December 15 at 10:00.
    Departure: December 18 at 18:00.
    Hotel area: Central London.
    Travel pace: moderate.
    Interests: history, architecture, museums, local food.

    Use the following places as candidate activities:
    - British Museum
    - Tower of London
    - Tower Bridge
    - Westminster Abbey
    - Buckingham Palace
    - Natural History Museum
    - Covent Garden
    - Borough Market

    Their coordinates and addresses must be resolved using
    the available tools if needed.

    Requirements:
    1. Group geographically close places into the same day.
    2. Use get_distance_matrix to compare travel times
       between candidate locations.
    3. Use get_directions when detailed route information
       is needed.
    4. Schedule outdoor activities with weather in mind,
       if weather information is available in the input.
    5. Include reasonable meal breaks and free time.
    6. Avoid repeating places.
    7. Do not invent opening hours, prices, coordinates,
       or travel durations.
    8. Clearly identify assumptions and missing information.

    Return a day-by-day itinerary with explanations.
    """

    print("Running Itinerary Agent...")
    print("Destination: London")
    print("Dates: December 15-17, 2026")

    result = await agent.ainvoke(
        {"messages": [{"role": "user", "content": prompt}]}, run_config()
    )

    print("\n--- Agent trace ---")

    for message in result["messages"]:
        print(f"\n{type(message).__name__}")

        if message.content:
            print(message.content)

        for call in getattr(message, "tool_calls", []):
            print(f"Tool: {call['name']}")
            print(f"Arguments: {call['args']}")

    print("\n--- Final answer ---")
    print(result["messages"][-1].content)


if __name__ == "__main__":
    asyncio.run(main())
