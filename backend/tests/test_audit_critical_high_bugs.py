"""Regression tests for Critical & High bugs identified in the Orbit Slop Audit."""
from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest

from domain.alert_conditions import _passes, _scalar_pair
from domain.discovery import aligned_common_sessions, aligned_sector_strength
from models import CandleData
from models.plan_engine import PlanDraft
from models.tws_execution_assistant import QuoteSnapshot
from routers.health import health_details
from services.db import DatabaseService
from services.live_trade_card import (
    can_lock_to_entry,
    partial_fill_info,
    trade_pnl,
    worst_case_estimate,
)
from services.plan_engine import PlanEngine
from services.sectors import SectorService
from tests.test_option_spreads import NOW as SPREAD_NOW, _bear_put_draft, _mock_spread_adapter
from tests.test_phase6_live import LiveBroker
from tests.test_plan_engine import NOW, client
from tests.test_plan_order_status_batch import ACCOUNT, ACCOUNT_HASH, CountingDb, StubBroker


async def _seed_partial_short_live_trade(db, broker, api) -> str:
    short_draft = {
        "conid": 1, "instrument": "stock", "direction": "short",
        "entry": "100.00", "trigger": "100.04", "stop": "102.00",
        "targets": ["96.00", "92.00"], "risk_budget": "200", "horizon": "swing",
    }
    pid = (await api.post("/engine/plans", json=short_draft)).json()["id"]
    sent = await api.post(
        f"/engine/plans/{pid}/submit",
        json={"revision": 1, "idempotency_key": "short-live-001", "confirmed_hold": True},
    )
    assert sent.status_code == 200, sent.text
    lot0_entry = sent.json()["legs"][0]["order_ref"]
    await db.record_broker_execution("s-fill-1", {
        "execution_id": "s-fill-1", "order_ref": lot0_entry, "conid": 1, "account": "DU123456",
        "quantity": "50", "price": "100.20", "side": "SLD", "currency": "USD",
        "executed_at": (NOW - timedelta(minutes=5)).isoformat(),
    })
    await db.record_broker_commission("s-fill-1", {"amount": "1.00", "currency": "USD"})
    broker.open_orders = [o for o in broker.open_orders if o.order_ref != lot0_entry]
    broker.positions = [
        NS(conid=1, symbol="IREN", position=-50, avg_cost=100.20, market_price=98.20,
           market_value=-4910.0, unrealized_pnl=100.0, daily_pnl=100.0, sec_type="STK",
           multiplier="1", expiry=None, right=None, strike=None, account="DU123456"),
    ]
    broker.quote = QuoteSnapshot(bid=98.18, ask=98.22, last=98.20, received_at=NOW, market_data_type="live")
    return pid


async def _assert_short_stop_controls(broker, api, pid: str) -> None:
    assert (await api.post(f"/engine/live/trades/{pid}/tighten", json={"new_stop": "102.50"})).status_code == 409
    assert (await api.post(f"/engine/live/trades/{pid}/tighten", json={"new_stop": "98.20"})).status_code == 409
    tight = await api.post(f"/engine/live/trades/{pid}/tighten", json={"new_stop": "101.00"})
    assert tight.status_code == 200 and tight.json()["new_stop"] == "101.00"

    broker.quote = QuoteSnapshot(bid=100.00, ask=100.02, last=100.01, received_at=NOW, market_data_type="live")
    step_tight = await api.post(f"/engine/live/trades/{pid}/tighten", json={})
    assert step_tight.status_code == 200 and step_tight.json()["new_stop"] == "100.80"
    broker.quote = QuoteSnapshot(bid=98.18, ask=98.22, last=98.20, received_at=NOW, market_data_type="live")

    assert (await api.post(f"/engine/live/trades/{pid}/widen-preview", json={"new_stop": "100.50"})).status_code == 422
    w_ok = (await api.post(f"/engine/live/trades/{pid}/widen-preview", json={"new_stop": "103.00"})).json()
    assert w_ok["current_risk"] == "31.00" and w_ok["new_risk"] == "141.00" and w_ok["allowed"] is True
    w_over = (await api.post(f"/engine/live/trades/{pid}/widen-preview", json={"new_stop": "115.00"})).json()
    assert w_over["allowed"] is False and "max_risk" in w_over["blocks"]

    locked = await api.post(f"/engine/live/trades/{pid}/stop-to-entry")
    assert locked.status_code == 200 and locked.json()["new_stop"] == "100.20"
    assert (await api.post(f"/engine/live/trades/{pid}/stop-to-entry")).status_code == 409


async def test_bug1_and_bug5_short_live_trade_stop_edits_card_pnl_and_buy_to_cover_exit(tmp_path):
    db = DatabaseService(str(tmp_path / "short-live.db"))
    await db.initialize()
    broker = LiveBroker()
    broker.quote = QuoteSnapshot(bid=100.52, ask=100.55, last=100.53, received_at=NOW, market_data_type="live")
    broker.shortable_shares = AsyncMock(return_value=50_000.0)
    service = PlanEngine(db, broker, now=lambda: NOW)
    try:
        async with client(service) as api:
            pid = await _seed_partial_short_live_trade(db, broker, api)
            card = (await api.get("/engine/live")).json()["orbit_trades"][0]
            assert card["status"] == "partially_filled"
            assert card["unrealized_pnl"] == "100.00" and card["total_pnl"] == "99.00"
            assert card["worst_case"] == "-91.00" and card["can_stop_to_entry"] is True
            assert card["partial_fill"]["actual_risk"] == "90.00"

            assert (await api.post(f"/engine/live/trades/{pid}/cancel-remainder")).status_code == 200
            broker.open_orders = [o for o in broker.open_orders if not o.order_ref.endswith(":lot1_stop")]
            await _assert_short_stop_controls(broker, api, pid)

            exited = await api.post(f"/engine/live/trades/{pid}/exit")
            assert exited.status_code == 200 and broker.exited[-1]["action"] == "BUY"
            exit_ref = exited.json()["result"]["order_ref"]
            await db.record_broker_execution("s-cover", {
                "execution_id": "s-cover", "order_ref": exit_ref, "conid": 1, "account": "DU123456",
                "quantity": "50", "price": "98.20", "side": "BOT", "currency": "USD", "executed_at": NOW.isoformat(),
            })
            await db.record_broker_commission("s-cover", {"amount": "1.00", "currency": "USD"})
            ledger = (await api.get("/engine/state")).json()
            assert ledger["incomplete"] is False and ledger["trades"][0]["net_realized"] == "98.00"
    finally:
        await db.close()


def test_bug5_pure_short_card_helpers():
    short_draft = PlanDraft(
        conid=1, instrument="stock", direction="short",
        entry=Decimal("100.00"), stop=Decimal("102.00"),
        targets=[Decimal("95.00")], risk_budget=Decimal("200.00"),
    )
    u_gain, t_gain = trade_pnl(
        open_qty=Decimal("50"), bought=Decimal("50"), avg_entry=Decimal("100.00"),
        current_px=Decimal("96.00"), realized_pnl=Decimal("-1.00"), multiplier=Decimal("1"),
        direction="short",
    )
    assert u_gain == Decimal("200.00") and t_gain == Decimal("199.00")

    wc_loss, note_loss = worst_case_estimate(
        draft=short_draft, open_qty=Decimal("50"), avg_entry=Decimal("100.00"),
        current_stop=Decimal("102.00"), realized_pnl=Decimal("0"), multiplier=Decimal("1"),
    )
    assert wc_loss == Decimal("-100.00") and "If stop is hit" in note_loss

    wc_lock, note_lock = worst_case_estimate(
        draft=short_draft, open_qty=Decimal("50"), avg_entry=Decimal("100.00"),
        current_stop=Decimal("99.00"), realized_pnl=Decimal("0"), multiplier=Decimal("1"),
    )
    assert wc_lock == Decimal("50.00") and "At or below entry by plan" in note_lock

    _, pfill = partial_fill_info(
        draft=short_draft, open_entries=[NS(order_id=1)], planned_qty=Decimal("100"),
        bought=Decimal("50"), open_qty=Decimal("50"), avg_entry=Decimal("100.00"),
        current_stop=Decimal("102.00"), multiplier=Decimal("1"), connected=True,
    )
    assert pfill is not None and pfill["actual_risk"] == "100.00"

    ctx = {"can_modify_stop": True, "draft": short_draft}
    assert can_lock_to_entry(ctx, Decimal("100.00"), Decimal("102.00"), Decimal("98.00")) is True
    assert can_lock_to_entry(ctx, Decimal("100.00"), Decimal("102.00"), Decimal("101.00")) is False
    assert can_lock_to_entry(ctx, Decimal("100.00"), Decimal("99.50"), Decimal("98.00")) is False


async def test_bug2_health_details_handles_db_and_trigger_exceptions_without_name_error():
    failing_db = NS(
        get_setting=AsyncMock(side_effect=RuntimeError("db read failed")),
        get_trigger_rules=AsyncMock(side_effect=RuntimeError("triggers read failed")),
    )
    adapter = NS(is_connected=lambda: True)
    scanner = NS(status=lambda: {"running": True, "waiting_for_auth": False, "last_run_at": None})

    payload = await health_details(adapter=adapter, scanner=scanner, db=failing_db)
    assert payload["overall"] == "error"
    by_label = {c["label"]: c for c in payload["checks"]}
    assert by_label["Database"]["ok"] is False and by_label["Database"]["severity"] == "error"
    assert by_label["Trigger Rules"]["ok"] is False and by_label["Trigger Rules"]["severity"] == "warning"


def test_bug3_scalar_pair_uses_previous_candle_close_for_ema_vwap_and_bbands():
    candles = [
        CandleData(time=1_700_000_000, open=99.0, high=101.0, low=97.0, close=98.0, volume=1_000.0),
        CandleData(time=1_700_086_400, open=98.5, high=104.0, low=98.0, close=103.0, volume=1_200.0),
    ]
    ema_res = NS(values=[NS(value=100.0), NS(value=101.0)])
    for ind in ("ema_20", "vwap"):
        curr, prev = _scalar_pair(ind, ema_res, 103.0, 1_200.0, candles)
        assert curr == pytest.approx(2.0) and prev == pytest.approx(-2.0)
        assert _passes("crosses_above", curr, 0.0, prev) is True

    bb_res = NS(values=[NS(lower=90.0, upper=110.0), NS(lower=92.0, upper=112.0)])
    bb_curr, bb_prev = _scalar_pair("bbands", bb_res, 103.0, 1_200.0, candles)
    assert bb_curr == pytest.approx(0.55) and bb_prev == pytest.approx(0.40)
    assert _passes("crosses_above", bb_curr, 0.50, bb_prev) is True


def test_bug4_aligned_common_sessions_preserves_benchmark_window_contract():
    spy = [
        {"date": "2026-11-02", "c": 100.0},
        {"date": "2026-11-03", "c": 101.0},
        {"date": "2026-11-04", "c": 102.0},
    ]
    common_tail, _, _ = aligned_common_sessions(spy[1:], spy)
    assert common_tail == ["2026-11-03", "2026-11-04"]

    common_missing_latest, _, _ = aligned_common_sessions(spy[:-1], spy)
    assert common_missing_latest == []
    assert aligned_sector_strength(spy[:-1], spy, 1) is None


async def _seed_short_status_plan(db, pid: str, conid: int) -> tuple[str, str]:
    draft = {
        "conid": conid, "instrument": "stock", "direction": "short",
        "entry": "100.00", "trigger": "100.50", "stop": "105.00",
        "targets": ["90.00"], "risk_budget": "500", "horizon": "swing",
    }
    await db.save_engine_plans_atomic([(pid, None, draft)], now=NOW)
    entry_ref, target_ref = f"orbit-{pid}-entry", f"orbit-{pid}-target"
    entry_leg = {"order_ref": entry_ref, "role": "entry", "action": "SELL", "quantity": "10", "conid": conid}
    target_leg = {"order_ref": target_ref, "role": "target", "action": "BUY", "quantity": "10", "conid": conid}
    await db.execute("INSERT INTO engine_bindings VALUES (?, ?)", (pid, ACCOUNT_HASH))
    await db.execute("INSERT INTO engine_orders VALUES (?, ?, 1, ?, 1)", (entry_ref, pid, json.dumps(entry_leg)))
    await db.execute("INSERT INTO engine_orders VALUES (?, ?, 1, ?, 1)", (target_ref, pid, json.dumps(target_leg)))
    return entry_ref, target_ref


async def test_bug6_short_stock_order_status_single_and_batched(tmp_path):
    db = CountingDb(str(tmp_path / "short-status.db"))
    await db.initialize()
    try:
        armed_e, _ = await _seed_short_status_plan(db, "s-armed", 51)
        part_e, _ = await _seed_short_status_plan(db, "s-partial", 52)
        open_e, open_t = await _seed_short_status_plan(db, "s-open", 53)
        closed_e, closed_t = await _seed_short_status_plan(db, "s-closed", 54)

        for eid, ref, conid, side, qty in (
            ("se1", part_e, 52, "SLD", "4"), ("se2", open_e, 53, "SLD", "10"), ("se3", open_t, 53, "BOT", "3"),
            ("se4", closed_e, 54, "SLD", "10"), ("se5", closed_t, 54, "BOT", "10"),
        ):
            await db.record_broker_execution(eid, {
                "execution_id": eid, "order_ref": ref, "conid": conid, "quantity": qty, "price": "100.00",
                "side": side, "account": ACCOUNT, "currency": "USD", "sec_type": "STK",
                "executed_at": (NOW - timedelta(minutes=5)).isoformat(),
            })

        open_orders = [
            NS(order_id=1, order_ref=armed_e, status="Submitted", side="SELL", quantity="10", order_type="STP LMT", conid=51, account=ACCOUNT),
            NS(order_id=2, order_ref=part_e, status="Submitted", side="SELL", quantity="6", order_type="STP LMT", conid=52, account=ACCOUNT),
            NS(order_id=3, order_ref=open_t, status="Submitted", side="BUY", quantity="7", order_type="LMT", conid=53, account=ACCOUNT),
        ]
        engine = PlanEngine(db, StubBroker(connected=True, open_orders=open_orders), now=lambda: NOW)
        plans = await db.engine_plans()
        db.read_locks = 0
        batch = await engine.plan_order_statuses(plans)
        assert db.read_locks == 2
        assert batch == {plan["id"]: await engine.plan_order_status(plan["id"]) for plan in plans}
        assert batch["s-armed"]["status"] == "armed" and batch["s-partial"]["status"] == "partially_filled"
        assert batch["s-open"]["status"] == "open" and "7 remaining" in batch["s-open"]["message"]
        assert batch["s-closed"]["status"] == "closed"
    finally:
        await db.close()


async def test_bug7_watch_updates_unanchored_option_spread_uses_combo_quote(tmp_path):
    db = DatabaseService(str(tmp_path / "watch-spread.db"))
    await db.initialize()
    try:
        adapter, _ = _mock_spread_adapter()
        tick_event = NS(received_at=SPREAD_NOW, entitlement="live", bid=6.99, ask=7.00)

        async def fake_watch_quotes(conid, *, contract_info):
            assert conid == 9001
            yield NS(event=tick_event, sequence=1, callback_ns=1_000_000)

        adapter.watch_quotes = fake_watch_quotes
        engine = PlanEngine(db, adapter, now=lambda: SPREAD_NOW)
        saved = await db.save_engine_plan(_bear_put_draft(option_anchor=None, watching=True, entry="4.00"), now=SPREAD_NOW)

        updates = [u async for u in engine.watch_updates(saved["id"], saved["revision"])]
        assert len(updates) == 1
        snap = updates[0]["snapshot"]
        assert snap["status"] == "at_entry" and snap["distance"] == "0.00"
    finally:
        await db.close()


async def test_bug8_rrg_momentum_does_not_flip_sign_when_mean_roc_negative_or_near_zero(monkeypatch):
    from services import sectors as sectors_mod

    monkeypatch.setattr(sectors_mod, "SECTORS_CACHE_TTL_SEC", 0)
    monkeypatch.setattr(
        sectors_mod, "SECTOR_ETFS",
        [{"symbol": "XLK", "name": "Technology"}, {"symbol": "XLF", "name": "Financials"}],
    )
    spy_closes = [100.0] * 68
    xlk_closes = [100.0 - 0.9 * i for i in range(50)] + [55.9 + 0.9 * (i + 1) for i in range(18)]
    xlf_closes = [100.0 + (1.0 if (i // 5) % 2 == 0 else -1.0) for i in range(55)] + [
        100.2 + 0.2 * i for i in range(13)
    ]
    histories = {cid: {"data": [{"c": c} for c in series]} for cid, series in ((1, spy_closes), (2, xlk_closes), (3, xlf_closes))}
    ibkr = NS(
        get_conid=AsyncMock(side_effect=lambda sym: {"SPY": 1, "XLK": 2, "XLF": 3}[sym]),
        history=AsyncMock(side_effect=lambda cid, **_kw: histories[cid]),
    )
    rrg = await SectorService(ibkr).get_rrg_data(force_refresh=True)
    by_sym = {row["symbol"]: row for row in rrg}

    assert by_sym["XLK"]["rs_ratio"] < 100.0 and by_sym["XLK"]["rs_momentum"] > 100.0
    assert by_sym["XLK"]["quadrant"] == "improving"
    assert 100.0 < by_sym["XLF"]["rs_momentum"] < 110.0
