import asyncio

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main() -> None:
    server_params = StdioServerParameters(
        command="uv",
        args=[
            "run",
            "python",
            "-m",
            "travel_agent.mcp_servers.travel_conditions.server",
        ],
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            print("Connected to Travel Conditions MCP Server")

            # 1. Check registered tools
            tools_result = await session.list_tools()
            tool_names = {tool.name for tool in tools_result.tools}

            for tool in tools_result.tools:
                print(f"- {tool.name}: {tool.description}")

            assert "get_weather_forecast" in tool_names, (
                "Missing tool: get_weather_forecast"
            )

            print("\nWeather tool is registered successfully!")

            # 2. Test real weather forecast
            # Eiffel Tower, Paris
            print("\nTesting get_weather_forecast...")

            result = await session.call_tool(
                "get_weather_forecast",
                arguments={
                    "latitude": 48.8584,
                    "longitude": 2.2945,
                    "forecast_days": 7,
                },
            )

            if result.is_error:
                raise RuntimeError(f"Weather forecast request failed: {result.content}")

            print("\nWeather forecast response:")
            for item in result.content:
                if hasattr(item, "text"):
                    print(item.text)
                else:
                    print(item)

            print("\nTravel Conditions MCP smoke test passed!")


if __name__ == "__main__":
    asyncio.run(main())
