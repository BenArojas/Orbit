"""Tests for defined-risk vertical option spreads (BAG combos), sizing, preflight, ledger, and whatIfOrder."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from models.plan_engine import PlanDraft
from models.tws_execution_assistant import QuoteSnapshot
from services.db import DatabaseService
from services.plan_engine import PlanEngine
from services.plan_ledger import fill_match_failure
from services.plan_packaging import sizing
from services.plan_preflight import _combo_quote_and_quality, _market_blocks, verify_engine_contract
from services.tws_bag_orders import build_bag_contract, build_bag_limit_order, validate_bag_spread_package
from services.tws_broker_adapter import TwsBrokerAdapter
from services.tws_engine_orders import TwsEngineOrders
from services.tws_whatif import preview_what_if

NOW = datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc)


def _bear_put_draft(**overrides) -> dict:
    base = {
        "conid": 9001, "instrument": "option_spread", "entry": "4.00", "risk_budget": "1000", "horizon": "intraday",
        "spread": {
            "spread_type": "bear_put", "long_conid": 9001, "short_conid": 9002,
            "long_strike": "5980", "short_strike": "5970", "expiry": "20261218", "right": "P",
            "underlying_conid": 416904, "underlying_symbol": "SPX",
        },
        "option_anchor": {
            "underlying_conid": 416904, "underlying_symbol": "SPX", "direction": "down",
            "trigger_price": "5980", "target_price": "5950", "stop_price": "5995", "trigger_condition": "below",
        },
    }
    base.update(overrides)
    return base


def _mock_spread_adapter():
    adapter = TwsBrokerAdapter()
    ib = MagicMock()
    ib.isConnected.return_value = True
    ib.managedAccounts.return_value = ["DU12345"]
    ib.openTrades.return_value = []
    ib.client.getReqId.side_effect = iter(range(200, 300))
    ib.whatIfOrderAsync = AsyncMock(return_value=SimpleNamespace(
        initMarginChange="800.00", maintMarginChange="800.00", equityWithLoanChange="-802.60",
        commission="2.60", minCommission="2.00", maxCommission="3.20", commissionCurrency="USD", warningText="",
    ))
    ib.placeOrder.side_effect = lambda _c, o: SimpleNamespace(
        order=o, orderStatus=SimpleNamespace(status="PreSubmitted"), advancedError="",
    )
    adapter._ib, adapter._state, adapter._connected_port = ib, "connected", 4002
    metas = {
        9001: {"conid": 9001, "symbol": "SPX", "secType": "OPT", "currency": "USD", "multiplier": "100", "right": "P", "strike": 5980.0, "expiry": "20261218", "min_tick": 0.05},
        9002: {"conid": 9002, "symbol": "SPX", "secType": "OPT", "currency": "USD", "multiplier": "100", "right": "P", "strike": 5970.0, "expiry": "20261218", "min_tick": 0.05},
    }
    quotes = {
        9001: QuoteSnapshot(bid=6.99, ask=7.00, last=7.00, market_data_type="live", received_at=NOW.isoformat(), entry_data_eligible=True, freshness="fresh"),
        9002: QuoteSnapshot(bid=3.00, ask=3.01, last=3.00, market_data_type="live", received_at=NOW.isoformat(), entry_data_eligible=True, freshness="fresh"),
    }
    adapter.contract_metadata = AsyncMock(side_effect=lambda cid: metas[cid])
    adapter.get_quote = AsyncMock(side_effect=lambda cid, **_kw: quotes[cid])
    adapter.entry_account_snapshot = AsyncMock(return_value={
        "summary": {"BuyingPower": {"value": "50000", "currency": "USD"}}, "summary_freshness": "fresh", "received_at": NOW.isoformat(),
    })
    adapter.get_reconciliation = lambda: SimpleNamespace(positions=[], open_orders=[])
    adapter.refresh_open_orders = AsyncMock()
    return adapter, ib


def test_vertical_spread_validation_and_deterministic_sizing():
    draft = PlanDraft.model_validate(_bear_put_draft())
    sized = sizing(draft, Decimal("0.05"))
    assert sized["quantity"] == 2
    assert sized["unit_risk"] == "400.00"
    assert sized["planned_risk"] == "800.00"
    assert sized["max_profit"] == "1200.00"
    assert sized["breakeven"] == "5976.00"
    with pytest.raises(ValueError, match="strictly less than spread width"):
        PlanDraft.model_validate(_bear_put_draft(entry="10.00"))


def test_verify_spread_rejects_mismatched_broker_strikes_or_right():
    draft = PlanDraft.model_validate(_bear_put_draft())
    wrong_long = {"symbol": "SPX", "secType": "OPT", "currency": "USD", "multiplier": "100", "right": "C", "strike": 5980.0, "expiry": "20261218"}
    wrong_short = {"symbol": "SPX", "secType": "OPT", "currency": "USD", "multiplier": "100", "right": "C", "strike": 5970.0, "expiry": "20261218"}
    with pytest.raises(ValueError, match="match draft right"):
        verify_engine_contract(wrong_long, draft, short_metadata=wrong_short)


def test_combo_quote_decimal_precision_and_bag_ledger_match():
    long_q = QuoteSnapshot(bid=6.80, ask=6.90, market_data_type="live", received_at=NOW.isoformat())
    short_q = QuoteSnapshot(bid=2.80, ask=2.90, market_data_type="live", received_at=NOW.isoformat())
    combo, quality = _combo_quote_and_quality(long_q, short_q, NOW)
    blocks = _market_blocks(SimpleNamespace(), SimpleNamespace(entry=Decimal("4.10"), trigger=None), SimpleNamespace(max_spread=Decimal("1")), quality, combo)
    assert blocks == []

    ref = {"payload": json.dumps({"conid": 9001, "sec_type": "BAG", "combo_conids": [9001, 9002]}),
           "account_hash": hashlib.sha256(b"DU12345").hexdigest()}
    assert fill_match_failure({"conid": 99999, "sec_type": "BAG", "account": "DU12345"}, ref) is None
    assert fill_match_failure({"conid": 9002, "sec_type": "OPT", "account": "DU12345"}, ref) is None


def test_bag_contract_and_multi_lot_stock_whatif_quantity():
    meta = {"symbol": "SPX", "secType": "BAG", "currency": "USD", "combo_legs": [
        {"conid": 9001, "ratio": 1, "action": "BUY", "exchange": "SMART"},
        {"conid": 9002, "ratio": 1, "action": "SELL", "exchange": "SMART"},
    ]}
    legs = [{"role": "entry", "order_ref": "ORBIT:P2:p1:1:entry", "action": "BUY", "order_type": "LMT", "limit": "4.00", "quantity": 2, "tif": "DAY", "transmit": True}]
    validate_bag_spread_package(meta, legs)
    assert build_bag_contract(meta).secType == "BAG"
    assert build_bag_limit_order("DU12345", 101, legs[0]).lmtPrice == 4.0

    orders = TwsEngineOrders(SimpleNamespace(_ib=SimpleNamespace(client=SimpleNamespace(getReqId=lambda: 1))))
    stk_leg = {"action": "BUY", "order_type": "LMT", "tif": "DAY", "transmit": False, "limit": "20", "quantity": 5, "role": "lot0_entry", "order_ref": "lot0"}
    _, sim = orders.build_whatif_entry(conid=1, metadata={"secType": "STK", "symbol": "AAPL", "currency": "USD"},
                                       legs=[stk_leg, {**stk_leg, "role": "lot1_entry"}], account="DU123")
    assert sim.totalQuantity == 10.0


async def test_spread_preflight_whatif_and_bag_submission(tmp_path):
    db = DatabaseService(str(tmp_path / "spread.db"))
    await db.initialize()
    try:
        adapter, ib = _mock_spread_adapter()
        engine = PlanEngine(db, adapter, now=lambda: NOW)
        saved = await db.save_engine_plan(_bear_put_draft(risk_budget="500"), now=NOW)
        preview = await engine.preview(saved["id"], 1)
        assert preview["eligible"] is True, preview["blocks"]
        assert preview["what_if"]["status"] == "available"
        assert preview["what_if"]["commission"] == "2.60"
        sub = await engine.submit(saved["id"], 1, "spread-idem-001")
        assert sub["duplicate"] is False
        sent_contract, sent_order = ib.placeOrder.call_args.args
        assert sent_contract.secType == "BAG" and sent_order.lmtPrice == 4.0
    finally:
        await db.close()


def test_bag_two_leg_fill_reconciles_open_and_negative_net_ask_is_ineligible():
    from services.plan_ledger import _plan_fill_state
    from models.plan_engine import GuardSettings
    draft = PlanDraft.model_validate(_bear_put_draft(risk_budget="500"))
    ref_payload = json.dumps({"conid": 9001, "sec_type": "BAG", "combo_conids": [9001, 9002], "quantity": 1, "action": "BUY"})
    refs = {"ORBIT:P2:p1:1:entry": {"plan_id": "p1", "payload": ref_payload, "account_hash": "h"}}
    fills = [
        {"execution_id": "e1", "order_ref": "ORBIT:P2:p1:1:entry", "conid": 9001, "sec_type": "OPT", "side": "BOT",
         "quantity": "1", "price": "7.00", "currency": "USD", "executed_at": NOW.isoformat(), "commission": {"amount": "1.00", "currency": "USD"}},
        {"execution_id": "e2", "order_ref": "ORBIT:P2:p1:1:entry", "conid": 9002, "sec_type": "OPT", "side": "SLD",
         "quantity": "1", "price": "3.00", "currency": "USD", "executed_at": NOW.isoformat(), "commission": {"amount": "1.00", "currency": "USD"}},
    ]
    state, _, loss, incomplete = _plan_fill_state("p1", fills, refs, draft, GuardSettings(), lambda: NOW, NOW.date())
    assert state["status"] == "open" and loss == Decimal(0) and incomplete is False

    bad_long = QuoteSnapshot(bid=1.00, ask=1.10, market_data_type="live", received_at=NOW.isoformat())
    bad_short = QuoteSnapshot(bid=2.00, ask=2.10, market_data_type="live", received_at=NOW.isoformat())
    _, bad_q = _combo_quote_and_quality(bad_long, bad_short, NOW)
    assert bad_q["entry_data_eligible"] is False


async def test_whatif_fallback_when_disconnected():
    res = await preview_what_if(TwsBrokerAdapter(), conid=9001, metadata={"secType": "STK", "currency": "USD"}, legs=[])
    assert res.status == "unavailable"
