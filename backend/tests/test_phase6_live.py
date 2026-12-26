"""Phase 6 Live API: Scenarios 11-16 & 20, stop edits, Orbit-only flatten, holdings & working orders."""
from datetime import timedelta
from types import SimpleNamespace as NS

import pytest

from models.tws_execution_assistant import QuoteSnapshot
from services.db import DatabaseService
from services.plan_engine import PlanEngine
from services.tws_broker_adapter import TwsPlaceOrderGuardError
from tests.test_phase5_submission import PaperOrderBroker
from tests.test_plan_engine import NOW, client


class LiveBroker(PaperOrderBroker):
    def __init__(self):
        super().__init__()
        self.quote = QuoteSnapshot(bid=19.40, ask=19.42, last=19.41, received_at=NOW, market_data_type="live")
        self.metadata_by_conid = {
            1: {"secType": "STK", "currency": "USD", "min_tick": .01, "symbol": "IREN"},
            10: {"secType": "STK", "currency": "USD", "min_tick": .01, "symbol": "NVDA"},
            20: {"secType": "OPT", "currency": "USD", "min_tick": .01, "symbol": "PLTR", "multiplier": "100", "right": "C", "strike": 80.0, "expiry": "20261121"},
        }
        self.modified_stops = []
        self.exited = []
        self.protected = []
        self.working_canceled = []
        self.working_order_history = {}
        self.defer_cancellation = False

    async def contract_metadata(self, conid):
        return self.metadata_by_conid.get(conid, {"secType": "STK", "currency": "USD", "min_tick": .01, "symbol": f"S{conid}"})

    async def get_quote(self, conid, *args, **kwargs):
        if conid == 10:
            return QuoteSnapshot(bid=182.38, ask=182.42, last=182.40, received_at=NOW, market_data_type="live")
        if conid == 20:
            return QuoteSnapshot(bid=1.80, ask=1.90, last=1.85, received_at=NOW, market_data_type="live")
        return self.quote

    async def entry_account_snapshot(self):
        return {
            "summary": {
                "BuyingPower": {"value": self.power, "currency": "USD"},
                "TotalCashValue": {"value": "18400", "currency": "USD"},
                "NetLiquidation": {"value": "42000", "currency": "USD"},
            },
            "summary_freshness": "fresh",
            "received_at": NOW.isoformat(),
        }

    async def submit_engine_package(self, *, conid, metadata, legs):
        out = await super().submit_engine_package(conid=conid, metadata=metadata, legs=legs)
        # Attach parent_id & stop_price so Live stop-modify checks mirror real TWS open orders.
        id_by_role = {leg["role"]: res["order_id"] for leg, res in zip(legs, out)}
        for order, leg in zip(self.open_orders[-len(legs):], legs):
            order.conid = conid
            order.symbol = metadata.get("symbol", str(conid))
            order.parent_id = id_by_role.get(leg.get("parent_role")) if leg.get("parent_role") else None
            order.oca_group = None
            order.stop_price = float(leg["price"]) if leg["order_type"] == "STP" else (float(leg["trigger"]) if leg.get("trigger") else None)
            order.lmt_price = float(leg["limit"]) if leg.get("limit") else (float(leg["price"]) if leg["order_type"] == "LMT" else None)
        return out

    def modify_engine_stop(self, order_id, *, expected_order_ref, new_stop, reducing):
        if not self.connected:
            raise TwsPlaceOrderGuardError("not_connected")
        if getattr(self, "_kill_switch_active", False) and not reducing:
            raise TwsPlaceOrderGuardError("kill_switch_active")
        match = next((o for o in self.open_orders if o.order_id == order_id and o.order_ref == expected_order_ref), None)
        if match is None:
            raise TwsPlaceOrderGuardError("order_not_found")
        if not getattr(match, "parent_id", None) and getattr(match, "oca_group", None):
            raise TwsPlaceOrderGuardError("oca_group_modify_unsupported")
        match.stop_price = float(new_stop)
        self.modified_stops.append((order_id, expected_order_ref, float(new_stop), reducing))
        return {"order_id": order_id, "order_ref": expected_order_ref, "stop_price": float(new_stop), "status": "PreSubmitted"}

    async def exit_engine_position(self, *, conid, metadata, quantity, order_ref, cancel_order_ids, action="SELL"):
        if not self.connected:
            raise TwsPlaceOrderGuardError("not_connected")
        self.open_orders = [o for o in self.open_orders if o.order_id not in set(cancel_order_ids)]
        self.positions = [p for p in self.positions if p.conid != conid]
        self.exited.append({"conid": conid, "quantity": quantity, "order_ref": order_ref, "canceled": cancel_order_ids, "action": action})
        return {"order_id": 900, "order_ref": order_ref, "quantity": quantity, "canceled_order_ids": cancel_order_ids, "status": "Filled"}

    def protect_holding_stop(self, *, conid, metadata, quantity, stop_price):
        if not self.connected:
            raise TwsPlaceOrderGuardError("not_connected")
        oid = self.next_order_id
        self.next_order_id += 1
        self.open_orders.append(NS(
            order_id=oid, conid=conid, symbol=metadata.get("symbol", str(conid)), side="SELL",
            quantity=quantity, order_type="STP", lmt_price=None, stop_price=float(stop_price),
            status="PreSubmitted", parent_id=None, oca_group=None, order_ref=f"ORBIT:HOLD:{conid}:stop",
        ))
        self.protected.append((conid, quantity, float(stop_price)))
        return {"order_id": oid, "order_ref": f"ORBIT:HOLD:{conid}:stop", "stop_price": float(stop_price), "quantity": quantity, "status": "PreSubmitted"}

    def cancel_working_order(self, order_id, *, reducing):
        if not self.connected:
            raise TwsPlaceOrderGuardError("not_connected")
        self.working_canceled.append((order_id, reducing))
        if self.defer_cancellation:
            next(o for o in self.open_orders if o.order_id == order_id).status = "PendingCancel"
            return {"order_id": order_id, "status": "PendingCancel"}
        self.open_orders = [o for o in self.open_orders if o.order_id != order_id]
        self.working_order_history[order_id] = "Cancelled"
        return {"order_id": order_id, "status": "Cancelled"}

    def working_order_status(self, order_id):
        return next((o.status for o in self.open_orders if o.order_id == order_id), self.working_order_history.get(order_id))


@pytest.mark.parametrize("terminal_status", ["Cancelled", "Filled"])
async def test_working_stop_removal_waits_for_broker_terminal_status(tmp_path, terminal_status):
    db = DatabaseService(str(tmp_path / "pending-stop.db"))
    await db.initialize()
    broker = LiveBroker()
    broker.defer_cancellation = True
    broker.positions = [NS(conid=10, symbol="NVDA", position=20, avg_cost=121.30, market_price=182.40,
                           market_value=3648.0, unrealized_pnl=1222.0, daily_pnl=51., sec_type="STK",
                           multiplier="1", expiry=None, right=None, strike=None)]
    broker.open_orders = [NS(order_id=802, conid=10, symbol="NVDA", side="SELL", quantity=20,
                             order_type="STP", lmt_price=None, stop_price=160., status="PreSubmitted",
                             parent_id=None, oca_group=None, order_ref="MANUAL:STOP")]
    service = PlanEngine(db, broker, now=lambda: NOW)
    path = "/engine/live/working-orders/802"
    try:
        async with client(service) as api:
            first = await api.post(f"{path}/cancel", json={"confirmed_hold": True})
            repeated = await api.post(f"{path}/cancel", json={"confirmed_hold": True})
            assert first.json()["result"]["status"] == repeated.json()["result"]["status"] == "PendingCancel"
            assert broker.working_canceled == [(802, False)]
            assert (await api.get(f"{path}/cancellation")).json()["status"] == "PendingCancel"
            broker.open_orders = []
            assert (await api.get(f"{path}/cancellation")).json()["status"] is None
            broker.working_order_history[802] = terminal_status
            assert (await api.get(f"{path}/cancellation")).json()["status"] == terminal_status
    finally:
        await db.close()


async def test_external_short_actions_fail_closed_and_cover_stop_requires_hold(tmp_path):
    db = DatabaseService(str(tmp_path / "short-holding.db"))
    await db.initialize()
    broker = LiveBroker()
    broker.positions = [NS(conid=10, symbol="NVDA", position=-20, avg_cost=200., market_price=182.40,
                           market_value=-3648.0, unrealized_pnl=None, daily_pnl=-51., sec_type="STK",
                           multiplier="1", expiry=None, right=None, strike=None, account="DU123456")]
    cover = NS(order_id=802, conid=10, symbol="NVDA", side="BUY", quantity=20, order_type="STP",
               lmt_price=None, stop_price=200., status="Submitted", parent_id=None, oca_group=None, order_ref="MANUAL:STOP")
    broker.open_orders = [cover]
    service = PlanEngine(db, broker, now=lambda: NOW)
    try:
        async with client(service) as api:
            snapshot = (await api.get("/engine/live")).json()
            assert snapshot["holdings"][0]["protection_status"] == "protected"
            assert snapshot["holdings"][0]["unrealized_pct"] == 8.8
            assert snapshot["account_summary"]["total_open_risk_at_stops"] == "352.00"
            assert snapshot["working_orders"][0]["requires_hold"] is True
            for endpoint in ["close", "protect"]:
                result = await api.post(f"/engine/live/holdings/10/{endpoint}", json={"stop_price": "170.00"})
                assert result.status_code == 409
                assert "Manage short holdings at IBKR" in result.json()["detail"]["message"]
            assert not broker.exited and not broker.protected
            cancel = "/engine/live/working-orders/802/cancel"
            assert (await api.post(cancel, json={"confirmed_hold": False})).status_code == 409
            assert not broker.working_canceled
            assert (await api.post(cancel, json={"confirmed_hold": True})).status_code == 200
            assert broker.working_canceled == [(802, False)]
    finally:
        await db.close()


async def test_phase6_live_stop_edits_forks_partial_catchup_and_orbit_only_flatten(tmp_path):
    db = DatabaseService(str(tmp_path / "live.db"))
    await db.initialize()
    broker = LiveBroker()
    broker.quote.bid, broker.quote.ask, broker.quote.last = 18.88, 18.89, 18.89
    service = PlanEngine(db, broker, now=lambda: NOW)
    try:
        async with client(service) as api:
            # Auth boundary on new Live routes.
            assert (await api.get("/engine/live", headers={"X-Orbit-Session": "bad"})).status_code == 401
            assert (await api.post("/engine/live/flatten-orbit", headers={"X-Orbit-Session": "bad"})).status_code == 401

            # Create and submit a 2-target IREN breakout plan (588 shares -> 294 + 294).
            draft = {"conid": 1, "entry": "18.90", "trigger": "18.85", "stop": "18.05", "targets": ["19.85", "20.85"], "risk_budget": "500"}
            pid = (await api.post("/engine/plans", json=draft)).json()["id"]
            sent = (await api.post(f"/engine/plans/{pid}/submit", json={"revision": 1, "idempotency_key": "live-key-001", "confirmed_hold": True})).json()
            assert len(sent["legs"]) == 6

            # Scenario 14: Partial fill (294 of 588 filled; lot1_entry still open) -> cancel remainder keeps stops!
            lot0_entry = sent["legs"][0]["order_ref"]
            await db.record_broker_execution("fill-1", {
                "execution_id": "fill-1", "order_ref": lot0_entry, "conid": 1, "account": "DU123456",
                "quantity": "294", "price": "18.86", "side": "BOT", "currency": "USD", "executed_at": (NOW - timedelta(minutes=5)).isoformat(),
            })
            await db.record_broker_commission("fill-1", {"amount": "1.00", "currency": "USD"})
            # Remove filled lot0_entry from open orders; keep lot1_entry + stops/targets open.
            broker.open_orders = [o for o in broker.open_orders if o.order_ref != lot0_entry]
            broker.positions = [
                NS(conid=1, symbol="IREN", position=294, avg_cost=18.86, market_price=19.40, market_value=5703.6, unrealized_pnl=158.76, daily_pnl=158.76, sec_type="STK", multiplier="1", expiry=None, right=None, strike=None),
                # Scenario 16: non-Orbit holdings (unprotected stock NVDA + PLTR option) & non-Orbit working orders.
                NS(conid=10, symbol="NVDA", position=40, avg_cost=121.30, market_price=182.40, market_value=7296.0, unrealized_pnl=2444.0, daily_pnl=102.0, sec_type="STK", multiplier="1", expiry=None, right=None, strike=None),
                NS(conid=20, symbol="PLTR", position=2, avg_cost=310.0, market_price=1.85, market_value=370.0, unrealized_pnl=-250.0, daily_pnl=-52.0, sec_type="OPT", multiplier="100", expiry="20261121", right="C", strike=80.0),
            ]
            broker.open_orders.extend([
                NS(order_id=801, conid=10, symbol="NVDA", side="BUY", quantity=5.0, order_type="LMT", lmt_price=170.0, stop_price=None, status="Submitted", parent_id=None, oca_group=None, order_ref="MANUAL:BUY"),
                NS(order_id=802, conid=10, symbol="NVDA", side="SELL", quantity=40.0, order_type="STP", lmt_price=None, stop_price=160.0, status="PreSubmitted", parent_id=None, oca_group=None, order_ref="MANUAL:STOP"),
            ])
            broker.quote.bid, broker.quote.ask, broker.quote.last = 19.38, 19.42, 19.40

            snap = (await api.get("/engine/live")).json()
            trade = snap["orbit_trades"][0]
            assert trade["partial_fill"] is not None
            assert trade["partial_fill"]["filled"] == "294" and trade["partial_fill"]["unfilled"] == "294"
            rem = await api.post(f"/engine/live/trades/{pid}/cancel-remainder")
            assert rem.status_code == 200
            assert len(rem.json()["canceled"]) == 1 and rem.json()["canceled"][0]["order_ref"].endswith(":lot1_entry")
            assert rem.json()["open_quantity"] == "294"
            assert rem.json()["protection_status"] == "mismatch"
            warn_snap = (await api.get("/engine/live")).json()["orbit_trades"][0]
            assert warn_snap["protection_warning"] and "588.0 of 294" in warn_snap["protection_warning"]
            # Once IBKR removes canceled parent's child stop, surviving stop matches filled qty cleanly.
            saved_lot1_stop = next(o for o in broker.open_orders if o.order_ref.endswith(":lot1_stop"))
            broker.open_orders = [o for o in broker.open_orders if o.order_ref != saved_lot1_stop.order_ref]
            assert (await api.get("/engine/live")).json()["orbit_trades"][0]["protection_warning"] is None
            broker.open_orders.append(saved_lot1_stop)

            # Scenario 12 & 13: Tighten (1-click, works while locked), Widen (needs reason + hold + max_risk check), Stop to entry.
            broker._kill_switch_active = True
            tight = await api.post(f"/engine/live/trades/{pid}/tighten", json={"new_stop": "18.25"})
            assert tight.status_code == 200 and tight.json()["new_stop"] == "18.25"
            # Widen while locked or over max_risk is refused.
            widen_locked = await api.post(f"/engine/live/trades/{pid}/widen", json={"new_stop": "18.10", "expected_stop": "18.25", "reason": "Support sits right below", "confirmed_hold": True})
            assert widen_locked.status_code == 409
            broker._kill_switch_active = False
            over_preview = (await api.post(f"/engine/live/trades/{pid}/widen-preview", json={"new_stop": "16.00"})).json()
            assert over_preview["allowed"] is False and "max_risk" in over_preview["blocks"]
            assert (await api.post(f"/engine/live/trades/{pid}/widen", json={"new_stop": "18.15", "expected_stop": "18.25", "reason": "short", "confirmed_hold": True})).status_code == 422
            widened = await api.post(f"/engine/live/trades/{pid}/widen", json={"new_stop": "18.15", "expected_stop": "18.25", "reason": "Support is just below", "confirmed_hold": True})
            assert widened.status_code == 200 and widened.json()["new_stop"] == "18.15"

            # Scenario 11: Target 1 fill activates fork -> choosing stop_to_entry moves stop to 18.86 & clears fork.
            await db.record_broker_execution("fill-2", {
                "execution_id": "fill-2", "order_ref": sent["legs"][3]["order_ref"], "conid": 1, "account": "DU123456",
                "quantity": "100", "price": "18.86", "side": "BOT", "currency": "USD", "executed_at": (NOW - timedelta(minutes=4)).isoformat(),
            })
            await db.record_broker_commission("fill-2", {"amount": "0.50", "currency": "USD"})
            await db.record_broker_execution("t1-fill", {
                "execution_id": "t1-fill", "order_ref": sent["legs"][1]["order_ref"], "conid": 1, "account": "DU123456",
                "quantity": "294", "price": "19.85", "side": "SLD", "currency": "USD", "executed_at": (NOW - timedelta(minutes=1)).isoformat(),
            })
            await db.record_broker_commission("t1-fill", {"amount": "1.00", "currency": "USD"})
            broker.positions[0].position = 100
            snap_t1 = (await api.get("/engine/live")).json()
            assert snap_t1["orbit_trades"][0]["target1_fork"]["active"] is True
            fork_res = await api.post(f"/engine/live/trades/{pid}/fork", json={"choice": "stop_to_entry"})
            assert fork_res.status_code == 200 and fork_res.json()["result"]["new_stop"] == "18.86"
            assert (await api.post(f"/engine/live/trades/{pid}/fork", json={"choice": "keep"})).status_code == 409
            assert (await api.get("/engine/live")).json()["orbit_trades"][0]["target1_fork"] is None

            # Scenario 15: Unmatched execution surfaces explicitly in catch_up.
            await db.record_broker_execution("ext-1", {
                "execution_id": "ext-1", "order_ref": "OUTSIDE", "conid": 10, "account": "DU123456",
                "quantity": "1", "price": "180", "side": "SLD", "currency": "USD", "executed_at": NOW.isoformat(),
            })
            assert (await api.get("/engine/live")).json()["catch_up"]["has_unmatched"] is True

            # Scenario 16: Working order cancel classification (entry = 1-click, protect = requires confirmed_hold).
            assert (await api.post("/engine/live/working-orders/802/cancel", json={"confirmed_hold": False})).status_code == 409
            assert (await api.post("/engine/live/working-orders/801/cancel", json={"confirmed_hold": False})).status_code == 200
            assert (await api.post("/engine/live/working-orders/802/cancel", json={"confirmed_hold": True})).status_code == 200
            # Protect unprotected NVDA stock holding; reject option protect.
            assert (await api.post("/engine/live/holdings/20/protect", json={"stop_price": "1.00"})).status_code == 422
            prot = await api.post("/engine/live/holdings/10/protect", json={"stop_price": "170.00"})
            assert prot.status_code == 200 and prot.json()["stop_price"] == "170.00"

            # Scenario 20: Disconnected status keeps catch-up/state readable and refuses mutations truthfully.
            broker.connected = False
            dc = (await api.get("/engine/live")).json()
            assert dc["connected"] is False and "Stops and targets already at IBKR keep working" in dc["disconnected_message"]
            assert (await api.post("/engine/live/flatten-orbit")).status_code == 503
            broker.connected = True

            # D45: Flatten all closes ONLY Orbit trades/armed orders; NVDA & PLTR holdings and NVDA stop stay untouched!
            flat = (await api.post("/engine/live/flatten-orbit")).json()
            assert flat["scope"] == "orbit_only" and len(flat["exited_trades"]) == 1
            assert flat["untouched_holdings_count"] == 2
            assert {p.conid for p in broker.positions} == {10, 20}
            assert any(o.conid == 10 and o.order_type == "STP" for o in broker.open_orders)
            # Duplicate exit on already-exited open quantity is refused (no oversell).
            assert (await api.post(f"/engine/live/trades/{pid}/exit")).status_code == 409
            # Market exit execution reconciles cleanly via registered :exit order_ref and closes trade.
            exit_ref = flat["exited_trades"][0]["result"]["order_ref"]
            await db.record_broker_execution("exit-fill", {
                "execution_id": "exit-fill", "order_ref": exit_ref, "conid": 1, "account": "DU123456",
                "quantity": "100", "price": "19.50", "side": "SLD", "currency": "USD", "executed_at": NOW.isoformat(),
            })
            await db.record_broker_commission("exit-fill", {"amount": "0.50", "currency": "USD"})
            closed_trade = (await api.get("/engine/live")).json()["orbit_trades"][0]
            assert closed_trade["status"] == "closed" and closed_trade["open_quantity"] == "0"
            assert closed_trade["protection_warning"] is None

            # Individual holding close works on NVDA.
            assert (await api.post("/engine/live/holdings/10/close")).status_code == 200
            assert {p.conid for p in broker.positions} == {20}
    finally:
        await db.close()
