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
            "travel_agent.mcp_servers.travel_geography.server",
        ],
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            print("Connected to Travel Geography MCP Server")

            # 1. Check registered tools
            tools_result = await session.list_tools()
            tool_names = {tool.name for tool in tools_result.tools}

            for tool in tools_result.tools:
                print(f"- {tool.name}: {tool.description}")

            expected_tools = {"get_directions", "get_distance_matrix"}
            assert expected_tools.issubset(tool_names), (
                f"Missing tools: {expected_tools - tool_names}"
            )

            print("\nBoth tools are registered successfully!")

            # 2. Test directions
            # Two points in central Warsaw: [longitude, latitude]
            locations = [
                [21.0122, 52.2297],
                [21.0067, 52.2319],
            ]

            print("\nTesting get_directions...")

            directions_result = await session.call_tool(
                "get_directions",
                arguments={
                    "coordinates": locations,
                    "profile": "driving-car",
                },
            )

            if directions_result.is_error:
                raise RuntimeError(
                    f"Directions request failed: {directions_result.content}"
                )

            print("Directions response:")
            for item in directions_result.content:
                if hasattr(item, "text"):
                    print(item.text)
                else:
                    print(item)

            # 3. Test distance matrix
            print("\nTesting get_distance_matrix...")

            matrix_result = await session.call_tool(
                "get_distance_matrix",
                arguments={
                    "locations": locations,
                    "profile": "driving-car",
                    "metrics": ["distance", "duration"],
                },
            )

            if matrix_result.is_error:
                raise RuntimeError(
                    f"Distance matrix request failed: {matrix_result.content}"
                )

            print("Distance matrix response:")
            for item in matrix_result.content:
                if hasattr(item, "text"):
                    print(item.text)
                else:
                    print(item)

            print("\nTravel Geography MCP smoke test passed!")


if __name__ == "__main__":
    asyncio.run(main())
