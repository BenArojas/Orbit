"""Explicit market-only MCP tools. No general FastAPI, broker, or DB interface."""
from typing import Annotated, Literal

from fastmcp import FastMCP
from pydantic import Field

SymbolArg = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9.]{0,9}$")]
ThemeIdArg = Annotated[str, Field(pattern=r"^[a-z0-9_]{1,64}$")]
PlaybookArg = Literal["lpb", "bo", "bor", "ath", "orb"] | None


def build_mcp(reads) -> FastMCP:
    server = FastMCP("Orbit market data")

    @server.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
    async def market_quote(symbol: SymbolArg) -> dict:
        """Read an explicitly named US stock's quote and freshness."""
        return await reads.quote(symbol)

    @server.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
    async def ticker_technicals(symbol: SymbolArg) -> dict:
        """Read completed-bar close, 20/50/200-day SMAs, 20-day ADR %, published RS, sector ETF, and earnings days."""
        return await reads.ticker_technicals(symbol)

    @server.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
    async def playbook_evaluation(symbol: SymbolArg, playbook_id: PlaybookArg = None) -> dict:
        """Evaluate Orbit's deterministic playbook rules on completed bars for a US stock."""
        return await reads.playbook_evaluation(symbol, playbook_id)

    @server.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
    async def themes_board() -> dict:
        """Read ranked market themes (Top 3 leaders, weeks in Top 5, RS vs SPY, breadth, 50 SMA ATR extension)."""
        return await reads.themes_board()

    @server.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
    async def theme_detail(theme_id: ThemeIdArg) -> dict:
        """Read ranked leading stocks inside one Orbit theme with 50 SMA extension and Entry/Trim/Exit signals."""
        return await reads.theme_detail(theme_id)

    @server.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
    async def theme_holds() -> dict:
        """Read active held stock positions joined with theme health, logged partial trims, and trim/exit guidance."""
        return await reads.theme_holds()

    return server
