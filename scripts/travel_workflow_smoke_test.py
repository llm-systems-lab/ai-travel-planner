import asyncio
import os
import traceback
from datetime import date
from typing import Any

from travel_agent.graph.builder import build_graph
from travel_agent.schemas import TravelRequest
from travel_agent.tracing import RUN_TYPE_ENV, run_config


def print_section(title: str) -> None:
    print(f"\n{'=' * 20} {title} {'=' * 20}", flush=True)


def print_workflow_result(result: dict[str, Any]) -> None:
    print_section("WORKFLOW RESULT")

    print(f"Status: {result.get('status')}")
    print(f"Flights: {len(result.get('flight_options', []))}")
    print(f"Hotels: {len(result.get('hotel_options', []))}")
    print(f"Places: {len(result.get('places', []))}")
    print(f"Itinerary days: {len(result.get('itinerary', []))}")
    print(f"Estimated cost: {result.get('estimated_total_cost')}")

    print_section("ERRORS")
    errors = result.get("errors", [])
    if errors:
        for error in errors:
            print(f"- {error}")
    else:
        print("No errors.")

    print_section("NOTES")
    notes = result.get("notes", [])
    if notes:
        for note in notes:
            print(f"- {note}")
    else:
        print("No notes.")

    final_plan = result.get("final_plan")

    if final_plan:
        print_section("FINAL TRAVEL PLAN")
        if hasattr(final_plan, "model_dump_json"):
            print(final_plan.model_dump_json(indent=2))
        else:
            print(final_plan)
    else:
        print_section("FINAL TRAVEL PLAN")
        print("No final plan was produced.")

    print(f"\nFinal workflow status: {result.get('status')}", flush=True)


async def main() -> None:
    print_section("SMOKE RUNNER STARTED")
    os.environ[RUN_TYPE_ENV] = "smoke"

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

    print("Building graph...", flush=True)

    try:
        graph = build_graph().compile()
    except Exception as exc:
        print_section("GRAPH BUILD FAILED")
        print(f"{type(exc).__name__}: {exc}")
        traceback.print_exc()
        return

    print("Graph compiled successfully.", flush=True)
    print("Starting Travel Planning Agent...", flush=True)
    print("Warsaw -> London | December 15-18, 2026", flush=True)

    print_section("GRAPH INVOCATION STARTED")

    try:
        result = await graph.ainvoke(initial_state, run_config())
    except Exception as exc:
        print_section("GRAPH INVOCATION FAILED")
        print(f"Exception type: {type(exc).__name__}")
        print(f"Exception: {exc}")
        traceback.print_exc()
        return

    print_section("GRAPH INVOCATION FINISHED")

    print_workflow_result(result)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nSmoke test interrupted by user.", flush=True)
