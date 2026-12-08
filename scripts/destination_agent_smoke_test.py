import asyncio
import os
import traceback

from travel_agent.agents.destination import create_destination_agent
from travel_agent.tracing import RUN_TYPE_ENV, run_config


async def main() -> None:
    os.environ[RUN_TYPE_ENV] = "smoke"
    try:
        agent, adapters = await create_destination_agent()
    except Exception as exc:
        print("\n--- Agent creation failed ---")
        print(f"Exception type: {type(exc).__name__}")
        print(f"Exception: {exc}")
        traceback.print_exc()
        return

    prompt = """
    Research London, United Kingdom, for a trip from
    December 15 to December 18, 2026.

    Please:
    1. Find up to 5 popular tourist attractions.
    2. Find up to 5 restaurants.
    3. Retrieve the weather forecast for the destination
       for the travel dates, if available.

    Resolve the destination coordinates before searching
    for attractions and restaurants.

    Use the available MCP tools.
    Include actual names, addresses, ratings, coordinates,
    descriptions, and weather data when returned by the tools.

    Do not invent missing information.
    Clearly mention if forecast data is unavailable
    for any of the requested dates.
    """

    print("Running Destination Agent...")
    print("Destination: London")
    print("Dates: December 15-18, 2026")

    try:
        result = await agent.ainvoke(
            {"messages": [{"role": "user", "content": prompt}]}, run_config()
        )
    except Exception as exc:
        print("\n--- Agent invocation failed ---")
        print(f"Exception type: {type(exc).__name__}")
        print(f"Exception: {exc}")
        traceback.print_exc()
        return
    finally:
        for adapter in adapters:
            await adapter.client.close()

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
