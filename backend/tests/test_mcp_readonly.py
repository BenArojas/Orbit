"""Exercise the actual authenticated listener, not the registration internals."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.exceptions import ToolError

from services.agent_mcp_transport import start_mcp, stop_mcp


async def test_read_only_listener_does_not_accept_sidecar_or_browser_calls():
    reads = SimpleNamespace(quote=AsyncMock(return_value={"symbol": "SPY", "bid": 100}))
    runtime = await start_mcp(reads)
    try:
        async with asyncio.timeout(5):
            while not runtime.server.started:
                await asyncio.sleep(0.01)
        async with httpx.AsyncClient(trust_env=False) as http:
            for headers in ({}, {"x-orbit-session": runtime.token},
                            {"Authorization": f"Bearer {runtime.token}", "Origin": "http://localhost"}):
                assert (await http.post(runtime.url, headers=headers, json={})).status_code == 401
            assert (await http.get(runtime.url.removesuffix("/mcp") + "/engine/live",
                                   headers={"Authorization": f"Bearer {runtime.token}"})).status_code == 404
        transport = StreamableHttpTransport(runtime.url, headers={"Authorization": f"Bearer {runtime.token}"})
        async with Client(transport) as client:
            tools = await client.list_tools()
            assert [tool.name for tool in tools] == [
                "market_quote",
                "ticker_technicals",
                "playbook_evaluation",
                "themes_board",
                "theme_detail",
                "theme_holds",
            ]
            assert all(tool.annotations.readOnlyHint is True for tool in tools)
            assert await client.list_resources() == []
            with pytest.raises(ToolError):
                await client.call_tool("market_quote", {"symbol": "http://localhost:8000"})
            with pytest.raises(ToolError):
                await client.call_tool("submit_order", {})
        assert await runtime.quote("SPY") == {"symbol": "SPY", "bid": 100}
        reads.quote.assert_awaited_once_with("SPY")
    finally:
        await stop_mcp(runtime)
