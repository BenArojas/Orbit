"""Explicit market-only MCP tools. No general FastAPI, broker, or DB interface."""
from fastmcp import FastMCP
from pydantic import Field
from typing import Annotated


def build_mcp(reads) -> FastMCP:
    server = FastMCP("Orbit market data")

    @server.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
    async def market_quote(symbol: Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9.]{0,9}$")]) -> dict:
        """Read an explicitly named US stock's quote and freshness."""
        return await reads.quote(symbol)

    return server
