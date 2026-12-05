"""Unit tests for parallel preflight, prewarm, Adaptive/MidPrice orders, and PlanLedgerCache."""
import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from models.plan_engine import PlanDraft
from services.db import DatabaseService
from services.plan_engine import PlanEngine
from services.plan_ledger_cache import PlanLedgerCache
from services.tws_engine_orders import TwsEngineOrders


def test_engine_leg_order_applies_adaptive_and_midprice_styles():
    eastern = ZoneInfo("America/New_York")
    base_leg = {
        "role": "lot0_entry", "order_ref": "ORBIT:P2:1:1:lot0_entry", "action": "BUY",
        "order_type": "LMT", "quantity": 10, "limit": "100.00", "tif": "DAY", "transmit": True,
    }
    adaptive = TwsEngineOrders._engine_leg_order(
        "DU123", 1, {}, eastern, {**base_leg, "execution_style": "adaptive_urgent"}
    )
    assert adaptive.algoStrategy == "Adaptive"
    assert adaptive.algoParams[0].tag == "adaptivePriority"
    assert adaptive.algoParams[0].value == "Urgent"

    mid = TwsEngineOrders._engine_leg_order(
        "DU123", 2, {}, eastern, {**base_leg, "execution_style": "midprice"}
    )
    assert mid.orderType == "MIDPRICE"

    contract = TwsEngineOrders._engine_contract(
        123, {"symbol": "MSFT", "secType": "STK", "listingExchange": "NASDAQ"}, "STK"
    )
    assert contract.primaryExchange == "NASDAQ"


async def test_plan_ledger_cache_reuses_until_db_write(tmp_path):
    db = DatabaseService(str(tmp_path / "ledger.db"))
    await db.initialize()
    cache = PlanLedgerCache()
    calls = 0

    class _FakeEngine:
        def __init__(self):
            from types import SimpleNamespace
            async def _noop():
                return None
            self.db = db
            self.adapter = SimpleNamespace(flush_storage=_noop, get_reconciliation=lambda: SimpleNamespace(open_orders=[]))
            self.now = lambda: datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)

        async def settings(self):
            from models.plan_engine import GuardSettings
            return GuardSettings()

    engine = _FakeEngine()
    r1 = await cache.get_or_reconcile(engine)
    seq_after_r1 = db._write_seq
    r2 = await cache.get_or_reconcile(engine)
    assert r1 is r2 and db._write_seq == seq_after_r1

    # Any DB write automatically bumps _write_seq and invalidates the cache
    await db.set_setting("orbit.engine.guardrails", '{"max_risk":"500"}')
    assert db._write_seq > seq_after_r1
    r3 = await cache.get_or_reconcile(engine)
    assert r3 is not r1
    await db.close()


def test_option_rejects_midprice_execution_style():
    import pytest
    with pytest.raises(ValueError, match="MidPrice"):
        PlanDraft(conid=999, instrument="option", entry=Decimal("3.50"), risk_budget=Decimal("400"),
                  execution_style="midprice")


async def test_ledger_cache_does_not_overwrite_concurrent_invalidation(tmp_path):
    from types import SimpleNamespace
    import services.plan_ledger_cache as plc
    db = DatabaseService(str(tmp_path / "race.db"))
    await db.initialize()
    cache = PlanLedgerCache()

    async def _noop():
        return None

    engine = SimpleNamespace(
        db=db,
        adapter=SimpleNamespace(flush_storage=_noop, get_reconciliation=lambda: SimpleNamespace(open_orders=[])),
        now=lambda: datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc),
        settings=lambda: asyncio.sleep(0, result=__import__("models.plan_engine", fromlist=["GuardSettings"]).GuardSettings()),
    )
    orig = plc.reconcile_ledger
    calls = 0

    async def _racing_reconcile(eng):
        nonlocal calls
        calls += 1
        res = await orig(eng)
        if calls == 1:
            cache.invalidate()  # Simulate a fill arriving mid-reconciliation!
        return res

    plc.reconcile_ledger = _racing_reconcile
    try:
        await cache.get_or_reconcile(engine)
        await cache.get_or_reconcile(engine)
        assert calls == 2  # Must NOT have cached the raced first snapshot!
    finally:
        plc.reconcile_ledger = orig
        await db.close()
