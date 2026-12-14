"""Isolated Plans browser fixture; fake paper broker only, no real IBKR transport."""
import json
import asyncio
import socket
import sys
from pathlib import Path
from time import monotonic_ns

from fastapi import Body

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ideas_fixture import fixture_app
from test_plan_engine import NOW
from test_phase5_submission import PaperOrderBroker
from models.tws_execution_assistant import QuoteSnapshot, TwsQuoteStreamEvent
from routers.plan_engine import engine
from services.plan_engine import PlanEngine
from services.tws_stream_hub import TimedQuote
from deps import get_db
from deps import require_product_data
from routers import options


class PlansBroker(PaperOrderBroker):
    async def watch_quotes(self, conid, *, contract_info):
        sequence = 0
        while self.connected:
            sequence += 1
            quote = await self.get_quote(conid)
            yield TimedQuote(TwsQuoteStreamEvent(conid=conid, bid=quote.bid, ask=quote.ask,
                                                received_at=quote.received_at, entitlement=quote.market_data_type),
                             sequence, monotonic_ns())
            await asyncio.sleep(0.15)

    async def contract_metadata(self, conid):
        if conid in (2, 3):
            return {"secType": "OPT", "currency": "USD", "min_tick": .01, "multiplier": "100",
                    "right": "C" if conid == 2 else "P", "expiry": "20261218", "strike": 20, "symbol": "NVDA"}
        return {**await super().contract_metadata(conid), "symbol": "NVDA"}

    async def get_quote(self, conid, *args, **kwargs):
        if conid in (2, 3):
            return QuoteSnapshot(bid=2.48, ask=2.50, received_at=NOW, market_data_type="live")
        return self.quote


class OptionData:
    async def option_expirations(self, symbol, conid):
        return ["20261218"]

    async def option_strikes(self, conid, month):
        return {"call": [20], "put": [20]}

    async def option_contract_info(self, conid, month, strike, right):
        return [{"conid": 2 if right == "C" else 3, "symbol": "NVDA", "right": right}]

    async def snapshot(self, **kwargs):
        return []


def app(path):
    application = fixture_app(path)
    db = application.dependency_overrides[get_db]()
    broker = PlansBroker()
    application.dependency_overrides[engine] = lambda: PlanEngine(db, broker, now=lambda: NOW)
    application.include_router(options.router)
    application.dependency_overrides[require_product_data] = lambda: OptionData()

    @application.get("/engine/scenarios")
    async def list_scenario_trees():
        return {"items": []}

    @application.post("/fixture/broker")
    async def control_broker(payload: dict = Body(default={})):
        if "connected" in payload:
            broker.connected = bool(payload["connected"])
        if "interrupt_mode" in payload:
            broker.interrupt_mode = payload["interrupt_mode"]
        if "ask" in payload:
            ask = float(payload["ask"])
            broker.quote = broker.quote.model_copy(update={"bid": ask - .01, "ask": ask})
        return {"connected": broker.connected, "placed_count": len(broker.placed_batches), "canceled_count": len(broker.canceled_orders)}

    return application


if __name__ == "__main__":
    import uvicorn
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    print(json.dumps({"port": sock.getsockname()[1]}), flush=True)
    uvicorn.run(app(sys.argv[1]), log_level="error", access_log=False, loop="asyncio", fd=sock.fileno())
