"""Bounded, read-only production-path capability check. Close Orbit first."""
import asyncio
import json
import logging
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from exceptions import ParallaxError
from services.db import DatabaseService
from services.tws_broker_adapter import TwsBrokerAdapter, TwsPlaceOrderGuardError
from services.tws_data import TwsDataService


async def check():
    adapter = TwsBrokerAdapter()
    result = {"checked_at": datetime.now(timezone.utc).isoformat(), "read_only": True, "checks": {}}

    async def step(name, operation, summarize, timeout=25):
        try:
            value = await asyncio.wait_for(operation(), timeout)
            result["checks"][name] = {"status": "returned", **summarize(value)}
            return value
        except (ParallaxError, TwsPlaceOrderGuardError, RuntimeError, OSError, TimeoutError) as exc:
            result["checks"][name] = {"status": "unavailable", "error": getattr(exc, "error_code", type(exc).__name__)}
            return None

    with tempfile.TemporaryDirectory(prefix="orbit-paper-data-") as temporary:
        db = DatabaseService(str(Path(temporary) / "read.db"))
        await db.initialize()
        try:
            await step("connection", lambda: adapter.connect("127.0.0.1", 4002, 1),
                       lambda _: adapter.paper_identity_evidence())
            if result["checks"]["connection"]["status"] != "returned":
                return result
            adapter.assert_paper_identity()
            data = TwsDataService(adapter, db)
            for symbol in ("SPY", "NVDA"):
                cid = await step(f"{symbol}_resolution", lambda: data.get_conid(symbol, sec_type="STK"),
                                 lambda value: {"conid": value})
                if cid is None:
                    continue
                await step(f"{symbol}_daily_history", lambda: data.history(cid, "5d", "1d"),
                           lambda value: {"bars": len(value["data"]), "source": value.get("source")}, timeout=40)
                await step(f"{symbol}_quote", lambda: adapter.get_quote(cid),
                           lambda value: {key: value.model_dump(mode="json").get(key) for key in
                                          ("market_data_type", "freshness", "entry_data_eligible", "unavailable_reason")}, timeout=20)
            await step("buying_power", adapter.entry_account_snapshot,
                       lambda value: {"freshness": value.get("summary_freshness")}, timeout=10)
            return result
        finally:
            await adapter.disconnect()
            await db.close()


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    print(json.dumps(asyncio.run(check()), allow_nan=False, indent=2))
