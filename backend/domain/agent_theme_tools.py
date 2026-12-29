"""Read-only Themes tool schemas and argument validation for Orbit's Agent."""
from __future__ import annotations

import json
import re
from typing import Any

THEMES_BOARD_TOOL = {
    "type": "function",
    "name": "themes_board",
    "description": "Read Orbit's ranked market themes (Top 3 leaders, weeks in Top 5, RS vs SPY, breadth, 50 SMA ATR extension, emerging clusters).",
    "parameters": {
        "type": "object",
        "properties": {},
        "required": [],
        "additionalProperties": False,
    },
    "strict": True,
}

THEME_DETAIL_TOOL = {
    "type": "function",
    "name": "theme_detail",
    "description": "Read ranked leading stocks inside one Orbit theme_id, including 50 SMA ATR extension, RS, Stage 2 status, and Entry/Trim/Exit signal.",
    "parameters": {
        "type": "object",
        "properties": {"theme_id": {"type": "string"}},
        "required": ["theme_id"],
        "additionalProperties": False,
    },
    "strict": True,
}

THEME_HOLDS_TOOL = {
    "type": "function",
    "name": "theme_holds",
    "description": "Read the user's active held stock positions joined with theme rank, breadth, 50 SMA extension, logged partial trims, and trim/exit guidance.",
    "parameters": {
        "type": "object",
        "properties": {},
        "required": [],
        "additionalProperties": False,
    },
    "strict": True,
}

THEME_TOOLS = [THEMES_BOARD_TOOL, THEME_DETAIL_TOOL, THEME_HOLDS_TOOL]
THEME_TOOL_NAMES = {"themes_board", "theme_detail", "theme_holds"}
_THEME_ID_RE = re.compile(r"^[a-z0-9_]{1,64}$")


async def execute_theme_tool(mcp: Any, name: str, raw_args: str) -> dict[str, Any]:
    """Validate arguments and dispatch a read-only Themes tool through MCP or MarketReads."""
    try:
        values = json.loads(raw_args) if raw_args else {}
        if not isinstance(values, dict):
            return {"status": "unavailable"}
    except (ValueError, TypeError):
        return {"status": "unavailable"}

    if name in {"themes_board", "theme_holds"}:
        if values:
            return {"status": "unavailable"}
        if hasattr(mcp, "call"):
            return await mcp.call(name, {})
        fn = getattr(mcp, name, None)
        return await fn() if callable(fn) else {"status": "unavailable"}

    if name == "theme_detail":
        tid = values.get("theme_id")
        if set(values) != {"theme_id"} or not isinstance(tid, str) or not _THEME_ID_RE.fullmatch(tid):
            return {"status": "unavailable"}
        if hasattr(mcp, "call"):
            return await mcp.call("theme_detail", {"theme_id": tid})
        fn = getattr(mcp, "theme_detail", None)
        return await fn(tid) if callable(fn) else {"status": "unavailable"}

    return {"status": "unavailable"}
