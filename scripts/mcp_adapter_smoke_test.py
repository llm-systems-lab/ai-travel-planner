import asyncio
import os
from pathlib import Path

from langchain.mcp import MCPAdapter

PROJECT_ROOT = Path(__file__).resolve().parents[1]

MCP_CONFIG = {
    "mcpServers": {
        "travel-search": {
            "command": "uv",
            "args": [
                "run",
                "--project",
                str(PROJECT_ROOT),
                "python",
                "-m",
                "travel_agent.mcp_servers.travel_search.server",
            ],
            "env": {
                **os.environ,
                "PYTHONPATH": str(PROJECT_ROOT / "src"),
            },
        }
    }
}


async def main() -> None:
    async with MCPAdapter(MCP_CONFIG) as adapter:
        tools = await adapter.list_tools()

        print("Available MCP tools:")

        for tool in tools:
            print(f"- {tool.name}: {tool.description}")

        tool_names = [tool.name for tool in tools]

        assert any("search_flights" in name for name in tool_names)
        assert any("search_hotels" in name for name in tool_names)

        print("\nMCPAdapter connection successful!")


if __name__ == "__main__":
    asyncio.run(main())
