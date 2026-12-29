"""Market-only projection shared by the separate MCP listener and thesis."""
from datetime import datetime, timezone

from exceptions import IBKRError
from services.agent_market_context import build_public_ticker_context
from services.market_data_quality import quote_quality


class MarketReads:
    def __init__(self, data, adapter, *, db=None, rs=None, assessment=None, themes=None):
        self.data, self.adapter = data, adapter
        self.db, self.rs, self.assessment, self.themes = db, rs, assessment, themes

    async def stock(self, symbol):
        conid = await self.data.get_conid(symbol, sec_type="STK")
        metadata = await self.adapter.contract_metadata(conid)
        if metadata.get("symbol") != symbol or metadata.get("currency") != "USD" or metadata.get("secType") != "STK":
            raise ValueError("A unique USD stock is required")
        return conid, metadata

    async def quote_for(self, conid, metadata):
        quote = await self.adapter.get_quote(conid, contract_info=metadata)
        quality = quote_quality(
            quote.received_at, quote.market_data_type, quote.bid, quote.ask, now=datetime.now(timezone.utc),
        )
        return {"bid": quote.bid, "ask": quote.ask, "market_data_type": quote.market_data_type, **quality}

    async def quote(self, symbol):
        try:
            conid, metadata = await self.stock(symbol)
            quote = await self.quote_for(conid, metadata)
        except (IBKRError, ValueError, TimeoutError):
            return {"symbol": symbol, "status": "unavailable"}
        if not quote["entry_data_eligible"]:
            return {"symbol": symbol, "status": "unavailable", "market_data_type": quote["market_data_type"]}
        return {"symbol": symbol, "status": "available", **quote}

    async def ticker_technicals(self, symbol: str) -> dict:
        try:
            ctx = await build_public_ticker_context(
                symbol, adapter=self.adapter, data=self.data, rs=self.rs, assessment=self.assessment, db=self.db,
            )
            ctx.pop("playbooks", None)
            return ctx
        except (IBKRError, ValueError, TimeoutError):
            return {"symbol": symbol, "status": "unavailable"}

    async def playbook_evaluation(self, symbol: str, playbook_id: str | None = None) -> dict:
        try:
            ctx = await build_public_ticker_context(
                symbol, adapter=self.adapter, data=self.data, rs=self.rs,
                assessment=self.assessment, db=self.db, playbook_id=playbook_id,
            )
            return {
                "symbol": ctx["symbol"],
                "status": ctx["status"],
                "daily_as_of": ctx["daily_as_of"],
                "market_posture": ctx["market_posture"],
                "rs_percentile": ctx["rs_percentile"],
                "playbooks": ctx["playbooks"],
            }
        except (IBKRError, ValueError, TimeoutError):
            return {"symbol": symbol, "status": "unavailable"}

    async def themes_board(self) -> dict:
        if self.themes is None:
            return {"status": "unavailable"}
        board = await self.themes.get_board()
        return {
            "status": "available",
            "as_of_session": board.as_of_session,
            "market_summary": board.market_summary.model_dump(),
            "actionable_hold_count": board.actionable_hold_count,
            "themes": [t.model_dump() for t in board.themes[:15]],
            "emerging_clusters": [c.model_dump() for c in board.emerging_clusters],
        }

    async def theme_detail(self, theme_id: str) -> dict:
        if self.themes is None:
            return {"theme_id": theme_id, "status": "unavailable"}
        detail = await self.themes.get_theme_detail(theme_id)
        if detail is None:
            return {"theme_id": theme_id, "status": "not_found"}
        stocks = [
            {k: v for k, v in s.model_dump().items() if k != "sparkline"}
            for s in detail.stocks
        ]
        return {
            "status": "available",
            "theme": detail.theme.model_dump(),
            "stocks": stocks,
            "missing_symbols": detail.missing_symbols,
        }

    async def theme_holds(self) -> dict:
        if self.themes is None:
            return {"status": "unavailable"}
        holds = await self.themes.get_holds()
        return {
            "status": "available",
            "thresholds": holds.thresholds.model_dump(),
            "items": [item.model_dump() for item in holds.items],
        }
