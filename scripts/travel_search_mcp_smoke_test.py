import asyncio

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    server_params = StdioServerParameters(
        command="uv",
        args=[
            "run",
            "python",
            "-m",
            "travel_agent.mcp_servers.travel_search.server",
        ],
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            # Initialize connection
            await session.initialize()
            print("Connected to Travel Search MCP Server")

            # Discover available tools
            tools_result = await session.list_tools()

            print("\nAvailable tools:")
            for tool in tools_result.tools:
                print(f"- {tool.name}: {tool.description}")

            tool_names = {tool.name for tool in tools_result.tools}

            assert "search_flights" in tool_names
            assert "search_hotels" in tool_names

            print("\nBoth tools are registered successfully!")

            # Call search_flights
            print("\nSearching flights: WAW -> LHR")

            result = await session.call_tool(
                "search_flights",
                arguments={
                    "departure_id": "WAW",
                    "arrival_id": "LON",
                    "outbound_date": "2026-12-15",
                    "return_date": "2026-12-18",
                    "flight_type": 1,
                },
            )

            if result.is_error:
                raise RuntimeError(f"MCP tool call failed: {result.content}")

            print("\nFlight search result:")
            for item in result.content:
                if hasattr(item, "text"):
                    print(item.text)
                else:
                    print(item)

            print("\nMCP smoke test passed!")


if __name__ == "__main__":
    asyncio.run(main())
