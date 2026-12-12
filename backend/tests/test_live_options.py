from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest

from models.tws_execution_assistant import QuoteSnapshot
from services.db import DatabaseService
from services.plan_engine import PlanEngine
from services.plan_live import LiveTradeService
from services.plan_store import PlanConflict
from tests.test_option_spreads import NOW, _bear_put_draft, _mock_spread_adapter
from tests.test_phase6_live import LiveBroker
from tests.test_plan_engine import client


def position(conid, signed_qty, *, account="DU12345", sec_type="OPT"):
    expiry, right, strike = ("20261121", "C", 80) if conid == 20 else (
        "20261218", "P", 5980 if conid == 9001 else 5970,
    )
    return NS(conid=conid, symbol=f"S{conid}", account=account, position=signed_qty, sec_type=sec_type,
              multiplier="100" if sec_type == "OPT" else "1", expiry=expiry, right=right, strike=strike,
              avg_cost=400, market_price=4, market_value=signed_qty * 400, daily_pnl=None, unrealized_pnl=None)


async def execution(db, ref, cid, side, *, account="DU12345", sec_type="OPT", quantity=1, exec_id=None):
    execution_id = exec_id or f"{ref}:{cid}:{side}"
    await db.record_broker_execution(execution_id, {
        "execution_id": execution_id, "order_ref": ref, "conid": cid, "account": account,
        "sec_type": sec_type, "side": side, "quantity": str(quantity),
        "price": {9001: "7.00", 9002: "3.00"}.get(cid, "4.00"),
        "executed_at": NOW.isoformat(), "currency": "USD",
    })


@pytest.fixture
async def mock_bag(tmp_path):
    db = DatabaseService(str(tmp_path / "spread-exit.db"))
    await db.initialize()
    try:
        adapter, ib = _mock_spread_adapter()
        engine = PlanEngine(db, adapter, now=lambda: NOW)
        plan = await db.save_engine_plan(_bear_put_draft(risk_budget="500"), now=NOW)
        submitted = await engine.submit(plan["id"], 1, "live-spread-test")
        broker_state = NS(positions=[], open_orders=[])
        adapter.get_reconciliation = lambda: broker_state
        adapter.exit_engine_position = AsyncMock()
        original_metadata = adapter.contract_metadata.side_effect
        adapter.contract_metadata = AsyncMock(side_effect=lambda cid: (
            {"conid": cid, "symbol": "SPX", "secType": "IND"} if cid == 416904 else original_metadata(cid)
        ))
        set_spread_quotes(adapter)
        ib.reset_mock()
        yield db, engine, adapter, ib, plan["id"], submitted["legs"][0]["order_ref"], broker_state
    finally:
        await db.close()


def set_spread_quotes(adapter, *, stale=False, delayed=False):
    generated = NOW - timedelta(hours=2) if stale else NOW
    quality = "delayed" if delayed else "live"
    quotes = {
        9001: QuoteSnapshot(bid=7.59, ask=7.61, last=9, close=10, market_data_type=quality, received_at=generated),
        9002: QuoteSnapshot(bid=3.09, ask=3.11, market_data_type=quality, received_at=NOW),
        416904: QuoteSnapshot(last=5972, close=6000, market_data_type="live", received_at=NOW),
    }
    adapter.get_quote = AsyncMock(side_effect=lambda cid, **_: quotes[cid])


def assert_spread_snapshot(snapshot, *, verified):
    trade = snapshot["orbit_trades"][0]
    option = trade["option_position"]
    assert {h["conid"] for h in snapshot["holdings"] if h["is_orbit"]} == {h["conid"] for h in snapshot["holdings"]}
    if verified:
        assert trade["status"] == option["state"] == "open"
        assert Decimal(option["entry_debit"]) == 4
        assert Decimal(option["entry_cost"]) == 400
        assert Decimal(option["mark"]) == Decimal("4.50")
        assert Decimal(option["open_pnl"]) == 50
        assert [Decimal(leg["quantity"]) for leg in option["legs"]] == [1, -1]
        assert Decimal(snapshot["account_summary"]["total_open_risk_at_stops"]) == 400
    else:
        assert trade["status"] == "check_positions"
        assert option["mark"] is None and option["open_pnl"] is None
        assert trade["unrealized_pnl"] is None and snapshot["account_summary"]["open_risk_incomplete"]


@pytest.mark.parametrize("fill_kind", ["legs", "combo", "both", "missing", "legacy"])
async def test_spread_exit_routes_reject_every_fill_shape_even_with_a_stale_snapshot(mock_bag, fill_kind):
    db, engine, adapter, ib, pid, ref, broker = mock_bag
    if fill_kind in {"combo", "both", "legacy"}:
        await execution(db, ref, 28812380, "BOT", sec_type="BAG")
    if fill_kind in {"legs", "both"}:
        await execution(db, ref, 9001, "BOT")
        await execution(db, ref, 9002, "SLD")
    if fill_kind == "missing":
        await execution(db, ref, 9001, "BOT")
    if fill_kind == "legacy":
        await db.execute(
            "UPDATE engine_orders SET payload=json_remove(payload, '$.combo_conids') WHERE order_ref=?", (ref,),
        )
    broker.positions = [position(9001, 1), *([] if fill_kind == "missing" else [position(9002, -1)])]
    async with client(engine) as api:
        snapshot = (await api.get("/engine/live")).json()
        assert snapshot["orbit_trades"][0]["can_exit"] is False
        assert_spread_snapshot(snapshot, verified=fill_kind in {"legs", "combo", "both"})
        assert all(not h["can_exit"] and h["exit_block_reason"] for h in snapshot["holdings"])
        for route in [f"trades/{pid}/exit", "holdings/9001/close", "holdings/9002/close", f"trades/{pid}/fork"]:
            response = await api.post(f"/engine/live/{route}", json={"choice": "exit"})
            assert response.status_code == 409
            assert "spread" in response.json()["detail"]["message"]
        flat = (await api.post("/engine/live/flatten-orbit")).json()
        assert not flat["exited_trades"] and not flat["canceled_armed"]
        assert [skip["plan_id"] for skip in flat["skipped_exits"]] == [pid]
    assert len(await db.engine_plan_orders(pid)) == 1
    adapter.exit_engine_position.assert_not_called()
    ib.placeOrder.assert_not_called()
    ib.cancelOrder.assert_not_called()


def working_entry(ref):
    return NS(order_ref=ref, order_id=11, conid=28812380, symbol="SPX", side="BUY", quantity=1,
              order_type="LMT", lmt_price=4.00, stop_price=None, parent_id=None, oca_group=None,
              status="Submitted", account="DU12345", sec_type="BAG")


async def test_flatten_cancels_only_the_verified_unfilled_combo_order(mock_bag, monkeypatch):
    db, engine, adapter, _, pid, ref, broker = mock_bag
    broker.open_orders = [working_entry(ref)]

    def cancel(order_id, *, expected_order_ref):
        assert (order_id, expected_order_ref) == (11, ref)
        broker.open_orders.clear()
        return {"order_id": order_id, "status": "Canceled"}

    monkeypatch.setattr(adapter, "cancel_engine_order", cancel)
    flat = await LiveTradeService(db, adapter, engine).flatten_orbit()
    assert [item["plan_id"] for item in flat["canceled_armed"]] == [pid]
    assert not flat["skipped_exits"] and not flat["exited_trades"]
    adapter.exit_engine_position.assert_not_called()


async def test_working_combo_filled_during_refresh_becomes_a_skip(mock_bag, monkeypatch):
    db, engine, adapter, _, pid, ref, broker = mock_bag
    broker.open_orders = [working_entry(ref)]

    async def fill_during_refresh():
        await execution(db, ref, 9002, "SLD")
        broker.positions = [position(9002, -1)]

    cancel = AsyncMock()
    monkeypatch.setattr(adapter, "refresh_open_orders", fill_during_refresh)
    monkeypatch.setattr(adapter, "cancel_engine_order", cancel)
    flat = await LiveTradeService(db, adapter, engine).flatten_orbit()
    assert not flat["canceled_armed"] and not flat["exited_trades"]
    assert [item["plan_id"] for item in flat["skipped_exits"]] == [pid]
    cancel.assert_not_called()
    adapter.exit_engine_position.assert_not_called()


@pytest.fixture
async def mixed_broker(tmp_path):
    db = DatabaseService(str(tmp_path / "mixed-options-exit.db"))
    await db.initialize()
    try:
        broker = LiveBroker()
        broker.assert_trading_identity = lambda: "DU12345"
        yield db, broker, PlanEngine(db, broker, now=lambda: NOW)
    finally:
        await db.close()


async def seed(db, draft, extra_leg=None, *, fills=True):
    plan = await db.save_engine_plan(draft, now=NOW)
    pid, cid = plan["id"], draft["conid"]
    ref = f"ORBIT:P2:{pid}:1:entry"
    leg = {"order_ref": ref, "role": "entry", "conid": cid, "quantity": 1, "action": "BUY",
           "order_type": "LMT", **(extra_leg or {})}
    account_hash = sha256(b"DU12345").hexdigest()
    await db.claim_engine_submission(pid, 1, [leg], account_hash, "test-submission")
    if fills:
        await execution(db, ref, cid, "BOT", sec_type="STK" if draft["instrument"] == "stock" else "OPT")
    return pid, ref


def option_draft(cid):
    return {"conid": cid, "instrument": "option", "entry": "4", "risk_budget": "500", "horizon": "intraday"}


async def test_partial_flatten_skips_shared_and_missing_leg_positions_but_exits_verified_option_and_stock(mixed_broker):
    db, broker, engine = mixed_broker
    spread_id, spread_ref = await seed(db, _bear_put_draft(), {"sec_type": "BAG", "combo_conids": [9001, 9002]})
    shared_id, _ = await seed(db, option_draft(9001))
    option_id, _ = await seed(db, option_draft(20))
    stock_id, _ = await seed(db, {"conid": 1, "instrument": "stock", "entry": "18.90", "stop": "18.05",
                                  "targets": ["19.85"], "risk_budget": "500", "horizon": "intraday"})
    broker.positions = [position(9001, 2), position(20, 1), position(1, 1, sec_type="STK")]
    service = LiveTradeService(db, broker, engine)
    stale = await service.live_snapshot()
    for trade in stale["orbit_trades"]:
        trade.update(can_exit=True, exit_block_reason=None)
    service.live_snapshot = AsyncMock(return_value=stale)
    with pytest.raises(PlanConflict, match="spread"):
        await service.exit_trade(shared_id)
    flat = await service.flatten_orbit()
    assert {s["plan_id"] for s in flat["skipped_exits"]} == {spread_id, shared_id}
    assert {item["plan_id"] for item in flat["exited_trades"]} == {option_id, stock_id}
    assert {order["conid"] for order in broker.exited} == {1, 20}
    assert {row["order_ref"] for row in await db.engine_plan_orders(spread_id)} == {spread_ref}
    assert len(await db.engine_plan_orders(shared_id)) == 1


async def test_account_switch_blocks_the_spread_and_mismatched_single_option(mixed_broker):
    db, broker, engine = mixed_broker
    spread_id, _ = await seed(db, _bear_put_draft(), {"sec_type": "BAG", "combo_conids": [9001, 9002]})
    option_id, _ = await seed(db, option_draft(20))
    broker.assert_trading_identity = lambda: "DU98765"
    broker.positions = [position(9001, 1, account="DU98765"), position(20, 1, account="DU98765")]
    service = LiveTradeService(db, broker, engine)
    for pid in (spread_id, option_id):
        with pytest.raises(PlanConflict, match="account"):
            await service.exit_trade(pid)
        assert len(await db.engine_plan_orders(pid)) == 1
    with pytest.raises(PlanConflict, match="account"):
        await service.close_holding(9001)
    assert not broker.exited


async def test_unsubmitted_spread_preview_does_not_claim_standalone_option(mixed_broker):
    db, broker, engine = mixed_broker
    plan = await db.save_engine_plan(_bear_put_draft(), now=NOW)
    pid = plan["id"]
    await db.register_engine_orders(pid, 1, [{"order_ref": f"ORBIT:P2:{pid}:1:entry", "role": "entry",
                                             "conid": 9001, "sec_type": "BAG", "combo_conids": [9001, 9002]}],
                                    sha256(b"DU12345").hexdigest())
    broker.positions = [position(9001, 1)]
    service = LiveTradeService(db, broker, engine)
    assert (await service.close_holding(9001))["conid"] == 9001
    assert len(broker.exited) == 1


async def test_unbound_opposite_option_positions_block_holding_close(mixed_broker):
    db, broker, engine = mixed_broker
    broker.positions = [position(9001, 1), position(9002, -1)]
    service = LiveTradeService(db, broker, engine)
    with pytest.raises(PlanConflict, match="unresolved contract ownership"):
        await service.close_holding(9001)
    assert not broker.exited


@pytest.mark.parametrize("delayed", [False, True])
async def test_spread_quote_expiry_retains_position_and_fresh_last_only_underlying(mock_bag, delayed):
    db, engine, adapter, ib, pid, ref, broker = mock_bag
    await execution(db, ref, 28812380, "BOT", sec_type="BAG")
    broker.positions = [position(9001, 1), position(9002, -1)]
    set_spread_quotes(adapter, stale=not delayed, delayed=delayed)
    snapshot = await LiveTradeService(db, adapter, engine).live_snapshot()
    trade = snapshot["orbit_trades"][0]
    option = trade["option_position"]
    assert option["state"] == "open" and Decimal(option["quantity"]) == 1
    assert Decimal(option["underlying"]["quote"]["price"]) == 5972
    assert option["underlying"]["quote"]["method"] == "last"
    assert Decimal(option["levels"]["trigger_price"]) == 5980
    if delayed:
        assert option["quote_source"] == "delayed" and Decimal(option["open_pnl"]) == 50
    else:
        assert option["legs"][0]["quote"]["age_seconds"] == 7200
        assert option["mark"] is None and trade["unrealized_pnl"] is None
    assert sorted(call.args[0] for call in adapter.get_quote.await_args_list) == [9001, 9002, 416904]
    reads = adapter.get_quote.await_count
    assert (await engine.plan_order_status(pid))["status"] == "open"
    assert adapter.get_quote.await_count == reads
    ib.placeOrder.assert_not_called()
    ib.cancelOrder.assert_not_called()


async def test_combo_with_conflicting_broker_leg_is_unverified(mock_bag):
    db, engine, adapter, _, pid, ref, broker = mock_bag
    await execution(db, ref, 28812380, "BOT", sec_type="BAG")
    broker.positions = [position(9001, 1), position(9002, -1)]
    broker.positions[0].strike = 5995
    snapshot = await LiveTradeService(db, adapter, engine).live_snapshot()
    trade = snapshot["orbit_trades"][0]
    assert trade["option_position"]["state"] == "check_positions"
    assert trade["option_position"]["mark"] is None and trade["unrealized_pnl"] is None
    assert snapshot["account_summary"]["total_open_risk_at_stops"] is None
    assert (await engine.plan_order_status(pid))["status"] == "check_positions"


async def test_stale_single_option_mark_never_uses_prior_close_and_exit_stays_available(mixed_broker):
    db, broker, engine = mixed_broker
    pid, _ = await seed(db, option_draft(20))
    broker.positions = [position(20, 1)]
    broker.get_quote = AsyncMock(return_value=QuoteSnapshot(
        bid=4.2, ask=4.3, last=5, close=4.25, received_at=NOW - timedelta(hours=2), market_data_type="live",
    ))
    service = LiveTradeService(db, broker, engine)
    trade = (await service.live_snapshot())["orbit_trades"][0]
    assert trade["can_exit"]
    option = trade["option_position"]
    assert option["state"] == "open" and option["underlying"] is None and option["levels"] is None
    assert option["mark"] is None and option["open_pnl"] is None
    assert (await service.exit_trade(pid))["plan_id"] == pid
    assert len(broker.exited) == 1


async def test_closed_option_preserves_realized_result_without_refreshing_quotes(mixed_broker):
    db, broker, engine = mixed_broker
    pid, _ = await seed(db, option_draft(20))
    broker.positions = [position(20, 1)]
    service = LiveTradeService(db, broker, engine)
    exit_ref = (await service.exit_trade(pid))["result"]["order_ref"]
    await execution(db, exit_ref, 20, "SLD")
    closed_fill = next(fill for fill in await db.broker_executions() if fill["order_ref"] == exit_ref)
    await db.record_broker_execution(closed_fill["execution_id"], {**closed_fill, "price": "4.50"})
    broker.get_quote = AsyncMock()
    trade = (await service.live_snapshot())["orbit_trades"][0]
    option = trade["option_position"]
    assert option["state"] == "closed" and Decimal(option["quantity"]) == 0
    assert Decimal(option["realized_pnl"]) == Decimal(trade["realized_pnl"]) == 50
    assert option["mark"] is None and option["open_pnl"] is None and not trade["can_exit"]
    broker.get_quote.assert_not_called()


async def test_disconnected_option_reloads_read_only_without_historical_carryover(mock_bag):
    db, engine, adapter, ib, _, ref, broker = mock_bag
    await execution(db, ref, 28812380, "BOT", sec_type="BAG")
    broker.positions = [position(9001, 1), position(9002, -1)]
    service = LiveTradeService(db, adapter, engine)
    ib.isConnected.return_value = False
    offline = (await service.live_snapshot())["orbit_trades"][0]
    assert offline["option_position"]["state"] == "disconnected_at_broker"
    assert offline["option_position"]["open_pnl"] is None and not offline["can_exit"]
    assert adapter.get_quote.await_count == 0
    ib.isConnected.return_value = True
    online = (await service.live_snapshot())["orbit_trades"][0]
    assert online["option_position"]["state"] == "open" and Decimal(online["option_position"]["open_pnl"]) == 50
    assert not online["can_exit"]
    adapter.exit_engine_position.assert_not_called()
    ib.placeOrder.assert_not_called()
    ib.cancelOrder.assert_not_called()
