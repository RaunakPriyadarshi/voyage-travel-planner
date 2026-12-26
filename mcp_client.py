
import asyncio
import os
import sys
from pathlib import Path

from langchain_mcp_adapters.client import MultiServerMCPClient

from config import (
    AVIATION_STACK_API_KEY,
    OPENWEATHER_API_KEY,
    TAVILY_API_KEY,
)


# ============================================================
# PROJECT PATHS
# ============================================================

BASE_DIR = Path(__file__).resolve().parent

SRC = BASE_DIR / "aviationstack-mcp" / "src"
TIMEOUT = float(os.getenv("TOOL_TIMEOUT", "45"))

SERVERS = {}
if TAVILY_API_KEY:
    SERVERS["tavily"] = {"transport": "streamable_http",
        "url": f"https://mcp.tavily.com/mcp/?tavilyApiKey={TAVILY_API_KEY}"}
if AVIATION_STACK_API_KEY:
    SERVERS["aviationstack"] = {"transport": "stdio", "command": sys.executable,
        "args": ["-m", "aviationstack_mcp", "mcp", "run"],
        "env": {**os.environ, "PYTHONPATH": str(SRC),
                "AVIATION_STACK_API_KEY": AVIATION_STACK_API_KEY}}
if OPENWEATHER_API_KEY:
    SERVERS["weather"] = {"transport": "stdio", "command": sys.executable,
        "args": [str(BASE_DIR / "custom_weather_mcp_server.py")],
        "env": {**os.environ, "OPENWEATHER_API_KEY": OPENWEATHER_API_KEY}}

client = MultiServerMCPClient(SERVERS)


# TOOL CACHE
# ============================================================

_tools_cache = {}


async def get_tools(server: str):
    """Load one server's tools, so a broken server does not block the others."""
    if server not in SERVERS:
        raise RuntimeError(f"{server}: API key not configured")
    _tools_cache.setdefault(server, None)
    if _tools_cache[server] is None:
        _tools_cache[server] = await asyncio.wait_for(
            client.get_tools(server_name=server), TIMEOUT)
    return _tools_cache[server]


async def call_tool(server: str, tool_name: str, args: dict = None):
    tools = await get_tools(server)
    tool = next((t for t in tools if t.name == tool_name), None)
    if tool is None:
        raise ValueError(f"MCP tool '{tool_name}' not found")
    return await asyncio.wait_for(tool.ainvoke(args or {}), TIMEOUT)


# ============================================================
# TAVILY MCP TOOLS
# ============================================================

async def tavily_search(query: str):
    return await call_tool(
        "tavily", "tavily_search",
        {
            "query": query,
        },
    )


# ============================================================
# AVIATIONSTACK MCP TOOLS
# ============================================================

async def list_airports(search: str = "", limit: int = 10):
    return await call_tool(
        "aviationstack", "list_airports",
        {
            "search": search,
            "limit": limit,
            "offset": 0,
        },
    )


async def list_airlines(search: str = "", limit: int = 10):
    return await call_tool(
        "aviationstack", "list_airlines",
        {
            "search": search,
            "limit": limit,
            "offset": 0,
        },
    )


# ============================================================
# WEATHER MCP TOOLS
# ============================================================

async def current_weather(city: str):
    return await call_tool(
        "weather", "get_current_weather",
        {
            "city": city,
        },
    )


async def forecast(city: str):
    return await call_tool(
        "weather", "get_forecast",
        {
            "city": city,
        },
    )
