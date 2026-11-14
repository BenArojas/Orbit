"""Read-only Phase 2 engine/data check against paper, with an isolated database."""
import asyncio
import json
import logging
import math
import sys
import tempfile
from datetime import datetime, timezone
from decimal import Decimal, ROUND_UP
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from services.db import DatabaseService
from services.plan_engine import PlanEngine
from services.plan_analysis import completed_bars, compare, indicator_evidence
from services.tws_broker_adapter import TwsBrokerAdapter, TwsPlaceOrderGuardError
from exceptions import ParallaxError
from services.tws_data import TwsDataService
from models.plan_engine import PlanDraft


async def check():
    adapter = TwsBrokerAdapter()
    with tempfile.TemporaryDirectory(prefix="orbit-phase2-engine-") as temporary:
        db = DatabaseService(str(Path(temporary) / "test.db"))
        await db.initialize()
        try:
            await adapter.connect("127.0.0.1", 4002, 1)
            adapter.assert_paper_identity()
            data = TwsDataService(adapter, db)
            conid = await data.get_conid("SPY", sec_type="STK")
            metadata = await data.contract_info(conid)
            quote = await adapter.get_quote(conid, contract_info=metadata)
            daily = completed_bars(await data.history(conid, "3y", "1d"), datetime.now(timezone.utc))
            prices = (quote.ask, quote.last, quote.close, daily[-1]["c"] if daily else None)
            reference = next((p for p in prices if p is not None and math.isfinite(p) and p > 0), None)
            if reference is None:
                raise RuntimeError("No usable price reference for the read-only draft")
            tick = Decimal(str(metadata["min_tick"]))
            entry = (Decimal(str(reference)) / tick).quantize(Decimal(1), rounding=ROUND_UP) * tick
            draft = PlanDraft(conid=conid, entry=entry, stop=entry-2, targets=[entry+3], risk_budget=10)
            record = await db.save_engine_plan(draft.model_dump(mode="json"))
            preview = await PlanEngine(db, adapter).preview(record["id"], 1)
            now = datetime.now(timezone.utc)
            weekly = completed_bars(await data.history(conid, "3y", "1w"), now, weekly=True)
            indicators = indicator_evidence(daily, weekly)
            peer = await data.get_conid("QQQ", sec_type="STK")
            peer_bars = completed_bars(await data.history(peer, "2y", "1d"), now)
            comparison = compare(daily, peer_bars)
            result = {"checked_at": now.isoformat(), "read_only": True,
                      "identity": adapter.paper_identity_evidence(), "order_calls": 0,
                      "preview": {"quantity": preview["sizing"]["quantity"], "eligible": preview["eligible"], "blocks": preview["blocks"]},
                      "daily_bars": len(daily), "weekly_bars": len(weekly), "indicators": indicators,
                      "compare_periods": comparison["periods"]}
            print(json.dumps(result, allow_nan=False, indent=2))
        finally:
            await adapter.disconnect()
            await db.close()


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    try:
        asyncio.run(check())
    except (TwsPlaceOrderGuardError, ParallaxError, RuntimeError, OSError, TimeoutError) as exc:
        print(json.dumps({"checked_at": datetime.now(timezone.utc).isoformat(), "read_only": True,
                          "status": "unavailable", "error": getattr(exc, "error_code", type(exc).__name__)}))
        raise SystemExit(1) from None
