import asyncio
from datetime import date

from travel_agent.graph.builder import build_graph
from travel_agent.schemas import TravelRequest


async def main() -> None:
    request = TravelRequest(
        origin="Warsaw, Poland",
        destination="London, United Kingdom",
        departure_date=date(2026, 12, 15),
        return_date=date(2026, 12, 18),
        adults=1,
        total_budget=1500,
        currency="EUR",
        interests=["history", "architecture", "museums", "local food"],
        travel_pace="moderate",
    )

    initial_state = {
        "request": request,
        "flight_options": [],
        "hotel_options": [],
        "places": [],
        "weather": None,
        "itinerary": [],
        "estimated_total_cost": None,
        "notes": [],
        "errors": [],
        "final_plan": None,
        "status": "pending",
    }

    graph = build_graph().compile()

    print("Starting Travel Planning Agent...")
    print("Warsaw → London | December 15-18, 2026")

    result = await graph.ainvoke(initial_state)

    print("\n--- Workflow result ---")
    print(f"Status: {result.get('status')}")
    print(f"Flights: {len(result.get('flight_options', []))}")
    print(f"Hotels: {len(result.get('hotel_options', []))}")
    print(f"Places: {len(result.get('places', []))}")
    print(f"Itinerary days: {len(result.get('itinerary', []))}")
    print(f"Estimated cost: {result.get('estimated_total_cost')}")
    print(f"Errors: {result.get('errors')}")

    final_plan = result.get("final_plan")

    if final_plan:
        print("\n--- Final Travel Plan ---")
        if hasattr(final_plan, "model_dump"):
            print(final_plan.model_dump_json(indent=2))
        else:
            print(final_plan)

    print(f"\nFinal workflow status: {result.get('status')}")


if __name__ == "__main__":
    asyncio.run(main())
