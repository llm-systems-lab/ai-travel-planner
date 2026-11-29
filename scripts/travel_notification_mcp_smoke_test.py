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
            "travel_agent.mcp_servers.travel_notification.server",
        ],
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            print("Connected to Travel Notification MCP Server")

            # 1. Check registered tools
            tools_result = await session.list_tools()
            tool_names = {tool.name for tool in tools_result.tools}

            for tool in tools_result.tools:
                print(f"- {tool.name}: {tool.description}")

            assert "send_travel_plan" in tool_names, "Missing tool: send_travel_plan"

            print("\nNotification tool is registered successfully!")

            # 2. Send a real test message to the configured Telegram chat
            test_message = (
                "Travel Planner MCP smoke test\n\n"
                "Your Telegram notification integration is working!"
            )

            print("\nSending test message to Telegram...")

            result = await session.call_tool(
                "send_travel_plan",
                arguments={"text": test_message},
            )

            if result.is_error:
                raise RuntimeError(f"Telegram delivery failed: {result.content}")

            print("\nTelegram response:")
            for item in result.content:
                if hasattr(item, "text"):
                    print(item.text)
                else:
                    print(item)

            print("\nTravel Notification MCP smoke test passed!")


if __name__ == "__main__":
    asyncio.run(main())
