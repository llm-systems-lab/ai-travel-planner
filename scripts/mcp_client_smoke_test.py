import asyncio
import json
import os
from pathlib import Path

from mcp import StdioServerParameters

from travel_agent.mcp_client.client import MCPClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]

SERVER_PARAMS = StdioServerParameters(
    command="uv",
    args=[
        "run",
        "python",
        "-m",
        "travel_agent.mcp_servers.travel_search.server",
    ],
    env={
        **os.environ,
        "PYTHONPATH": str(PROJECT_ROOT / "src"),
    },
    cwd=str(PROJECT_ROOT),
)


async def main() -> None:
    async with MCPClient(SERVER_PARAMS) as client:
        tools = await client.list_tools()

        print("Available tools:")
        for tool in tools:
            print(f"- {tool.name}")

        result = await client.call_tool(
            "search_flights",
            {
                "departure_id": "WAW",
                "arrival_id": "LHR",
                "outbound_date": "2026-12-15",
                "flight_type": 2,
                "adults": 1,
                "currency": "PLN",
            },
        )

        if result.is_error:
            print("MCP tool call failed:")
            for content in result.content:
                if hasattr(content, "text"):
                    print(content.text)
            return

        print("\nFlight search response:")

        for content in result.content:
            if hasattr(content, "text"):
                try:
                    data = json.loads(content.text)
                    print(json.dumps(data, indent=2, ensure_ascii=False)[:5000])
                except json.JSONDecodeError:
                    print(content.text[:5000])


if __name__ == "__main__":
    asyncio.run(main())
