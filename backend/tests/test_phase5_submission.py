"""Phase 5 submission: fresh send-time guards, idempotency, recovery, guardrail cancel, and options."""
from datetime import timedelta
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest

from services.db import DatabaseService
from services.plan_engine import PlanEngine
from services.tws_broker_adapter import (
    EngineSubmissionInterruptedError,
    TwsBrokerAdapter,
    TwsPlaceOrderGuardError,
)
from tests.test_plan_engine import Broker, DRAFT, NOW, client


class PaperOrderBroker(Broker):
    def __init__(self):
        super().__init__()
        self.connected = True
        self.open_orders = []
        self.placed_batches = []
        self.canceled_orders = []
        self.next_order_id = 500
        self.interrupt_mode = None  # "placed_then_drop" | "drop_without_broker_receipt"

    def is_connected(self):
        return self.connected

    def get_reconciliation(self):
        if not self.connected:
            return NS(positions=[], open_orders=[])
        return NS(positions=self.positions, open_orders=list(self.open_orders))

    async def refresh_open_orders(self):
        if not self.connected:
            raise RuntimeError("Disconnected")

    async def submit_engine_package(self, *, conid, metadata, legs):
        if not self.connected:
            raise TwsPlaceOrderGuardError("not_connected")
        self.assert_paper_identity()
        out = []
        for leg in legs:
            oid = self.next_order_id
            self.next_order_id += 1
            out.append({"role": leg["role"], "order_ref": leg["order_ref"], "order_id": oid, "status": "PreSubmitted"})
        if self.interrupt_mode == "drop_without_broker_receipt":
            self.connected = False
            raise EngineSubmissionInterruptedError("Socket dropped", sent_refs=[legs[0]["order_ref"]])
        self.placed_batches.append({"conid": conid, "metadata": metadata, "legs": legs})
        for leg, res in zip(legs, out):
            self.open_orders.append(NS(
                order_id=res["order_id"], order_ref=leg["order_ref"], status="PreSubmitted",
                side=leg["action"], quantity=float(leg["quantity"]), order_type=leg["order_type"],
            ))
        if self.interrupt_mode == "placed_then_drop":
            self.connected = False
            raise EngineSubmissionInterruptedError("Socket dropped after transmit", sent_refs=[l["order_ref"] for l in legs])
        return out

    def cancel_engine_order(self, order_id, *, expected_order_ref):
        if not self.connected:
            raise TwsPlaceOrderGuardError("not_connected")
        self.assert_paper_identity()
        match = next((o for o in self.open_orders if o.order_id == order_id and o.order_ref == expected_order_ref), None)
        if match is None:
            raise TwsPlaceOrderGuardError("order_not_found")
        self.open_orders = [o for o in self.open_orders if o.order_id != order_id]
        self.canceled_orders.append((order_id, expected_order_ref))
        return {"order_id": order_id, "order_ref": expected_order_ref, "status": "Cancelled"}


async def test_phase5_submission_guards_idempotency_and_manual_cancel_while_locked(tmp_path):
    db = DatabaseService(str(tmp_path / "submit.db"))
    await db.initialize()
    broker = PaperOrderBroker()
    service = PlanEngine(db, broker, now=lambda: NOW)
    try:
        async with client(service) as api:
            plan = (await api.post("/engine/plans", json=DRAFT)).json()
            pid = plan["id"]
            # Must require confirmed_hold=true and valid session.
            assert (await api.post(f"/engine/plans/{pid}/submit", json={"revision": 1, "idempotency_key": "key-12345678"})).status_code == 422
            assert (await api.post(f"/engine/plans/{pid}/submit", json={"revision": 1, "idempotency_key": "key-12345678", "confirmed_hold": True}, headers={"X-Orbit-Session": "wrong"})).status_code == 401

            # Fresh send-time guard blocks chase even if preview previously passed.
            assert (await api.post(f"/engine/plans/{pid}/preview", json={"revision": 1})).json()["eligible"] is True
            broker.quote.ask = 18.95
            blocked = await api.post(f"/engine/plans/{pid}/submit", json={"revision": 1, "idempotency_key": "key-chase-01", "confirmed_hold": True})
            assert blocked.status_code == 409
            assert "chase_limit" in blocked.json()["detail"]["blocks"]
            assert broker.placed_batches == []

            # Stale revision rejected with zero sends.
            broker.quote.ask = 18.89
            await api.post(f"/engine/plans/{pid}/revisions", json={"based_on": 1, "accept": True, "draft": DRAFT})
            stale = await api.post(f"/engine/plans/{pid}/submit", json={"revision": 1, "idempotency_key": "key-stale-01", "confirmed_hold": True})
            assert stale.status_code == 409
            assert broker.placed_batches == []

            # Valid send + idempotent replay + refusal of second key.
            payload = {"revision": 2, "idempotency_key": "key-valid-01", "confirmed_hold": True}
            sent = await api.post(f"/engine/plans/{pid}/submit", json=payload)
            assert sent.status_code == 200, sent.text
            assert sent.json()["duplicate"] is False
            assert sent.json()["order_state"]["status"] == "armed"
            assert len(broker.placed_batches) == 1
            replay = await api.post(f"/engine/plans/{pid}/submit", json=payload)
            assert replay.status_code == 200 and replay.json()["duplicate"] is True
            assert len(broker.placed_batches) == 1
            other_key = await api.post(f"/engine/plans/{pid}/submit", json={"revision": 2, "idempotency_key": "key-different", "confirmed_hold": True})
            assert other_key.status_code == 409 and len(broker.placed_batches) == 1

            # Risk-reducing cancel stays available even while daily-loss / kill-switch lock is active.
            broker._kill_switch_active = True
            canceled = await api.post(f"/engine/plans/{pid}/cancel-entry", json={"reason": "owner_cancel"})
            assert canceled.status_code == 200, canceled.text
            assert len(broker.canceled_orders) == 1
            assert broker.canceled_orders[0][1].endswith(":lot0_entry")
            assert canceled.json()["order_state"]["status"] == "canceled"
    finally:
        await db.close()


async def test_interruption_reconnect_and_disconnected_status_prevent_duplicates(tmp_path):
    db = DatabaseService(str(tmp_path / "recover.db"))
    await db.initialize()
    broker = PaperOrderBroker()
    service = PlanEngine(db, broker, now=lambda: NOW)
    try:
        async with client(service) as api:
            # Case 1: Broker accepted orders, then socket dropped before reply.
            p1 = (await api.post("/engine/plans", json=DRAFT)).json()["id"]
            broker.interrupt_mode = "placed_then_drop"
            interrupted = await api.post(f"/engine/plans/{p1}/submit", json={"revision": 1, "idempotency_key": "key-int-0001", "confirmed_hold": True})
            assert interrupted.status_code == 503
            assert interrupted.json()["detail"]["code"] == "submission_interrupted"
            assert interrupted.json()["detail"]["order_state"]["status"] == "disconnected_at_broker"

            # Disconnected status is truthful and cancel fails closed with 503.
            dc = (await api.get(f"/engine/plans/{p1}/order-status")).json()
            assert dc["status"] == "disconnected_at_broker" and dc["can_cancel"] is False and len(dc["at_broker_refs"]) == 3
            assert (await api.post(f"/engine/plans/{p1}/cancel-entry")).status_code == 503

            # Reconnect reconciles the resting order without duplicating it.
            broker.connected = True
            broker.interrupt_mode = None
            reconciled = (await api.get(f"/engine/plans/{p1}/order-status")).json()
            assert reconciled["status"] == "armed" and reconciled["can_cancel"] is True
            retry = await api.post(f"/engine/plans/{p1}/submit", json={"revision": 1, "idempotency_key": "key-int-0001", "confirmed_hold": True})
            assert retry.status_code == 200 and retry.json()["duplicate"] is True
            assert len(broker.placed_batches) == 1

            # Case 2: Socket dropped with zero broker receipt -> reconciled cleanly, no blind auto-resend.
            p2 = (await api.post("/engine/plans", json=DRAFT)).json()["id"]
            broker.interrupt_mode = "drop_without_broker_receipt"
            r2 = await api.post(f"/engine/plans/{p2}/submit", json={"revision": 1, "idempotency_key": "key-int-0002", "confirmed_hold": True})
            assert r2.status_code == 503
            broker.connected = True
            broker.interrupt_mode = None
            state2 = (await api.get(f"/engine/plans/{p2}/order-status")).json()
            assert state2["status"] == "interrupted_reconciled_none"
            assert (await api.post(f"/engine/plans/{p2}/submit", json={"revision": 1, "idempotency_key": "key-int-0002", "confirmed_hold": True})).status_code == 409
            assert len(broker.placed_batches) == 1
    finally:
        await db.close()


async def test_armed_guardrail_auto_cancel_and_single_leg_option_submission(tmp_path):
    db = DatabaseService(str(tmp_path / "guard-opt.db"))
    await db.initialize()
    broker = PaperOrderBroker()
    service = PlanEngine(db, broker, now=lambda: NOW)
    try:
        async with client(service) as api:
            # Arm a stock breakout, then tighten max_risk guardrail -> auto-cancels armed entry.
            stock_id = (await api.post("/engine/plans", json=DRAFT)).json()["id"]
            sent = await api.post(f"/engine/plans/{stock_id}/submit", json={"revision": 1, "idempotency_key": "key-guard-01", "confirmed_hold": True})
            assert sent.status_code == 200
            # Disconnected enforcement reports truthfully without faking cancel.
            broker.connected = False
            dc_check = (await api.post("/engine/guardrails/check-armed")).json()
            assert dc_check["connected"] is False and stock_id in dc_check["disconnected_plans"]
            assert dc_check["canceled"] == []

            broker.connected = True
            assert (await api.put("/engine/guardrails", json={"max_risk": "300"})).status_code == 200
            status = (await api.get(f"/engine/plans/{stock_id}/order-status")).json()
            assert status["status"] == "guardrail_canceled"
            assert "max_risk" in status["guardrail_reasons"]
            assert len(broker.canceled_orders) == 1

            # Long single-leg option submission sends exactly 1 BUY LMT leg, zero brackets.
            broker.metadata = {"secType": "OPT", "currency": "USD", "min_tick": .01, "multiplier": "100", "right": "C", "expiry": "20261218", "strike": 20, "symbol": "NVDA"}
            broker.quote.bid, broker.quote.ask = 2.48, 2.50
            opt_draft = {"conid": 2, "instrument": "option", "entry": "2.50", "risk_budget": "250"}
            opt_id = (await api.post("/engine/plans", json=opt_draft)).json()["id"]
            opt_sent = await api.post(f"/engine/plans/{opt_id}/submit", json={"revision": 1, "idempotency_key": "key-opt-0001", "confirmed_hold": True})
            assert opt_sent.status_code == 200, opt_sent.text
            assert len(opt_sent.json()["legs"]) == 1
            placed_opt = broker.placed_batches[-1]["legs"]
            assert len(placed_opt) == 1 and placed_opt[0]["action"] == "BUY" and placed_opt[0]["order_type"] == "LMT"
            assert placed_opt[0]["transmit"] is True
    finally:
        await db.close()


async def test_tws_adapter_submit_engine_package_shapes_and_safety():
    adapter = TwsBrokerAdapter()
    ib = MagicMock()
    ib.isConnected.return_value = True
    ib.managedAccounts.return_value = ["DU123456"]
    ib.client.getReqId.side_effect = iter(range(1000, 1020))
    placed = []

    def place_order(contract, order):
        placed.append((contract, order))
        return NS(order=order, orderStatus=NS(status="PreSubmitted"), advancedError="")

    ib.placeOrder.side_effect = place_order
    adapter._ib = ib
    adapter._state = "connected"
    adapter._connected_port = 4002

    # Stock intraday bracket: parentId linkage, no explicit OCA, TimeCondition, outsideRth=False.
    stock_legs = [
        {"role": "lot0_entry", "order_ref": "ORBIT:P2:p1:1:lot0_entry", "action": "BUY", "order_type": "STP LMT",
         "quantity": 10, "limit": "18.90", "trigger": "18.85", "tif": "GTD",
         "expires_at": (NOW + timedelta(hours=1)).isoformat(), "transmit": False},
        {"role": "lot0_target", "order_ref": "ORBIT:P2:p1:1:lot0_target", "action": "SELL", "order_type": "LMT",
         "quantity": 10, "price": "19.85", "parent_role": "lot0_entry", "tif": "GTC", "transmit": False},
        {"role": "lot0_stop", "order_ref": "ORBIT:P2:p1:1:lot0_stop", "action": "SELL", "order_type": "STP",
         "quantity": 10, "price": "18.05", "parent_role": "lot0_entry", "tif": "GTC", "transmit": False},
        {"role": "lot0_time", "order_ref": "ORBIT:P2:p1:1:lot0_time", "action": "SELL", "order_type": "MKT",
         "quantity": 10, "parent_role": "lot0_entry", "tif": "GTC", "transmit": True,
         "time_condition": "20261113 15:55:00 US/Eastern"},
    ]
    res = await adapter.submit_engine_package(conid=1, metadata={"secType": "STK", "currency": "USD", "symbol": "IREN"}, legs=stock_legs)
    assert len(res) == 4
    parent_id = placed[0][1].orderId
    assert all(o.account == "DU123456" and o.outsideRth is False and o.ocaGroup == "" and o.ocaType == 0 for _, o in placed)
    assert all(o.parentId == parent_id for _, o in placed[1:])
    assert len(placed[3][1].conditions) == 1

    # Option brackets refused at adapter boundary.
    with pytest.raises(TwsPlaceOrderGuardError, match="option_brackets_unsupported"):
        await adapter.submit_engine_package(
            conid=2,
            metadata={"secType": "OPT", "currency": "USD", "symbol": "NVDA", "expiry": "20261218", "strike": 20, "right": "C", "multiplier": "100"},
            legs=stock_legs[:2],
        )

    # Non-paper port refused before any placeOrder.
    adapter._connected_port = 4001
    with pytest.raises(TwsPlaceOrderGuardError):
        await adapter.submit_engine_package(
            conid=2,
            metadata={"secType": "OPT", "currency": "USD", "symbol": "NVDA", "expiry": "20261218", "strike": 20, "right": "C", "multiplier": "100"},
            legs=[{"role": "entry", "order_ref": "ORBIT:P2:p2:1:entry", "action": "BUY", "order_type": "LMT", "quantity": 1, "limit": "2.50", "tif": "DAY", "transmit": True}],
        )
