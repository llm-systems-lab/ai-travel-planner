import asyncio
import json
import os
from datetime import date

from travel_agent.agents.transport import create_transport_agent
from travel_agent.schemas import TravelRequest
from travel_agent.tracing import RUN_TYPE_ENV, run_config


async def main() -> None:
    os.environ[RUN_TYPE_ENV] = "smoke"
    request = TravelRequest(
        origin="Warsaw, Poland",
        destination="London, United Kingdom",
        departure_date=date(2026, 12, 15),
        return_date=date(2026, 12, 18),
        adults=1,
        currency="PLN",
    )

    agent, adapters = await create_transport_agent()

    prompt = f"""
    Research transport options for this trip.

    Travel request:
    {json.dumps(request.model_dump(mode="json"), indent=2)}

    Find BOTH:
    1. Round-trip flights from Warsaw (WAW) to London (LHR),
       departing December 15, 2026 and returning December 18, 2026.
    2. Hotels in London for December 15-18, 2026.

    Use the available MCP tools to perform both searches.
    Return the actual results, including prices and booking links
    when provided by the tools.
    Do not invent missing information.
    """

    print("Running Transport Agent...")
    print("Request: Warsaw → London, December 15-18, 2026")

    try:
        result = await agent.ainvoke(
            {"messages": [{"role": "user", "content": prompt}]}, run_config()
        )
    finally:
        for adapter in adapters:
            await adapter.client.close()

    print("\n--- Agent response ---")

    for message in result["messages"]:
        if getattr(message, "tool_calls", None):
            for call in message.tool_calls:
                print(f"\nTool called: {call['name']}")
                print(f"Arguments: {call['args']}")

    final_message = result["messages"][-1]

    print("\n--- Final answer ---")
    print(final_message.content)


if __name__ == "__main__":
    asyncio.run(main())
