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
            "travel_agent.mcp_servers.travel_discovery.server",
        ],
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            print("Connected to Travel Discovery MCP Server")

            # Discover available tools
            tools_result = await session.list_tools()

            print("\nAvailable tools:")
            for tool in tools_result.tools:
                print(f"- {tool.name}: {tool.description}")

            tool_names = {tool.name for tool in tools_result.tools}

            expected_tools = {
                "geocode",
                "search_attractions",
                "search_restaurants",
                "search_places",
            }

            assert expected_tools.issubset(tool_names), (
                f"Missing tools: {expected_tools - tool_names}"
            )

            print("\nAll four tools are registered successfully!")

            # Geocode Eiffel Tower
            print("\nGeocoding Eiffel Tower...")

            geocode_result = await session.call_tool(
                "geocode",
                arguments={
                    "address": "Eiffel Tower, Paris",
                },
            )

            if geocode_result.is_error:
                raise RuntimeError(f"Geocoding failed: {geocode_result.content}")

            print("\nGeocoding result:")
            for item in geocode_result.content:
                if hasattr(item, "text"):
                    print(item.text)
                else:
                    print(item)

            print("\nMCP smoke test passed!")


if __name__ == "__main__":
    asyncio.run(main())
