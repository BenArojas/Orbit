"""Market-only projection shared by the separate MCP listener and thesis."""
from datetime import datetime, timezone

from exceptions import IBKRError
from services.agent_market_context import build_public_ticker_context
from services.market_data_quality import quote_quality


class MarketReads:
    def __init__(self, data, adapter, *, db=None, rs=None, assessment=None):
        self.data, self.adapter = data, adapter
        self.db, self.rs, self.assessment = db, rs, assessment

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
