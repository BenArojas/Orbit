from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from ib_async import Contract

from models.option_management import OptionExitObservation
from models.tws_execution_assistant import QuoteSnapshot
from services.db import DatabaseService
from services.option_management import OptionManagementService
from services.plan_engine import PlanEngine
from services.tws_errors import TwsPlaceOrderGuardError
from tests.test_live_options import option_draft, position, seed
from tests.test_option_spreads import NOW, _bear_put_draft, _mock_spread_adapter
from tests.test_phase6_live import LiveBroker
from tests.test_plan_engine import client

BASE = "/engine/live/option-exits"


class ManagedBroker(LiveBroker):
    def __init__(self):
        super().__init__()
        self.paper = True
        self.manage_sent, self.manage_canceled = [], []
        self.observations = {}
        self.interrupt = False
        self.move_quote = False
        self.metadata_by_conid.update({
            cid: {"conid": cid, "symbol": "SPX", "secType": "OPT", "currency": "USD", "multiplier": "100",
                  "right": "P", "expiry": "20261218", "strike": strike, "min_tick": 0.05, "trading_class": "SPXW"}
            for cid, strike in ((9001, 5980), (9002, 5970))
        })
        self.metadata_by_conid[20]["expiry"] = "20261218"

    def assert_paper_identity(self):
        if not self.paper:
            raise TwsPlaceOrderGuardError("not_paper_port")
        return "DU12345"

    def assert_trading_identity(self):
        return "DU12345"

    async def managed_option_exit_exchange(self, account, ids):
        return "CBOE" if len(ids) == 2 else "SMART"

    async def get_quote(self, conid, **_kwargs):
        bid, ask = {9001: (6.95, 7.05), 9002: (2.95, 3.05), 20: (4.15, 4.25)}.get(conid, (100, 100.05))
        return QuoteSnapshot(bid=bid + (0.05 if self.move_quote else 0), ask=ask, market_data_type="live", received_at=NOW)

    async def submit_managed_option_exit(self, record, account):
        assert account == self.assert_paper_identity()
        oid = 800 + len(self.manage_sent)
        self.manage_sent.append(record)
        self.observations[record["order_ref"]] = OptionExitObservation(order_id=oid, status="Submitted", filled=0)
        conid = 28812380 if len(record["contract_ids"]) == 2 else record["contract_ids"][0]
        self.open_orders.append(NS(order_id=oid, order_ref=record["order_ref"], conid=conid, symbol="SPX",
                                   side="SELL", order_type="LMT", status="Submitted", quantity=record["quantity"]))
        if self.interrupt:
            raise TimeoutError("Lost acknowledgement")
        return self.observations[record["order_ref"]]

    async def managed_option_exit_observation(self, record, account):
        assert account == self.assert_paper_identity()
        return self.observations.get(record["order_ref"])

    def cancel_managed_option_exit(self, record, account, order_id):
        assert account == self.assert_paper_identity()
        self.manage_canceled.append(order_id)
        obs = self.observations[record["order_ref"]]
        self.observations[record["order_ref"]] = obs.model_copy(update={"status": "PendingCancel"})


async def fill(db, ref, cid, side, price, *, qty=1, kind="OPT", fee="0.50", at=NOW):
    execution_id = f"{ref}:{cid}:{side}:{at.isoformat()}"
    await db.record_broker_execution(execution_id, {
        "execution_id": execution_id, "order_ref": ref, "conid": cid, "account": "DU12345",
        "sec_type": kind, "side": side, "quantity": str(qty), "price": str(price),
        "executed_at": at.isoformat(), "currency": "USD",
    })
    await db.record_broker_commission(execution_id, {"currency": "USD", "amount": fee})


@pytest.fixture
async def spread_management(tmp_path):
    db = DatabaseService(str(tmp_path / "managed-option.db"))
    await db.initialize()
    try:
        broker = ManagedBroker()
        engine = PlanEngine(db, broker, now=lambda: NOW)
        pid, ref = await seed(db, _bear_put_draft(), {"sec_type": "BAG", "combo_conids": [9001, 9002], "quantity": 2}, fills=False)
        await fill(db, ref, 28812380, "BOT", 2, qty=2, kind="BAG", fee="1")
        broker.positions = [position(9001, 2), position(9002, -2)]
        yield db, broker, engine, pid
    finally:
        await db.close()


async def confirmed(api, pid, *, qty=1, limit="2.00", key="managed-key-00001"):
    draft = {"plan_id": pid, "quantity": qty, "limit_price": limit}
    response = await api.post(f"{BASE}/preview", json=draft)
    assert response.status_code == 200, response.text
    return response.json(), {**draft, "preview_token": response.json()["preview_token"], "idempotency_key": key, "confirmed": True}


async def test_paper_preview_submit_timeout_restart_and_generic_bypasses(spread_management):
    db, broker, engine, pid = spread_management
    async with client(engine) as api:
        preview, request = await confirmed(api, pid, limit="2.40")
        assert Decimal(preview["gross_proceeds"]) == 240 and Decimal(preview["gross_pnl"]) == 40
        assert preview["remaining_quantity"] == 1 and Decimal(preview["remaining_debit"]) == 200
        assert len(await db.engine_plan_orders(pid)) == 1 and not broker.manage_sent
        broker.interrupt = True
        uncertain = (await api.post(f"{BASE}/submit", json=request)).json()
        assert uncertain["status"] == "uncertain" and len(broker.manage_sent) == 1
        assert (await api.post(f"/engine/live/trades/{pid}/exit")).status_code == 409
        assert not (await api.post("/engine/live/flatten-orbit")).json()["exited_trades"]
        assert (await api.post("/engine/live/working-orders/800/cancel", json={"confirmed_hold": True})).status_code == 409
    restarted = PlanEngine(db, broker, now=lambda: NOW)
    async with client(restarted) as api:
        status = (await api.get(f"{BASE}/{pid}")).json()
        assert status["active"]["status"] == "working" and status["active"]["can_cancel"]
        duplicate = (await api.post(f"{BASE}/submit", json=request)).json()
        assert duplicate["order_ref"] == uncertain["order_ref"] and len(broker.manage_sent) == 1
        other = {**request, "idempotency_key": "managed-key-00002"}
        assert (await api.post(f"{BASE}/submit", json=other)).status_code == 409
        assert not broker.exited and not broker.working_canceled


async def test_only_exact_current_paper_order_can_cancel_and_ack_is_not_terminal(spread_management):
    _, broker, engine, pid = spread_management
    async with client(engine) as api:
        _, terms = await confirmed(api, pid)
        status = (await api.post(f"{BASE}/submit", json=terms)).json()
        request = {"plan_id": pid, "order_ref": status["order_ref"], "confirmed": True}
        wrong = {**request, "order_ref": "different-ref"}
        assert (await api.post(f"{BASE}/cancel", json=wrong)).status_code == 409
        cancel = (await api.post(f"{BASE}/cancel", json=request)).json()
        assert cancel["status"] == "cancel_pending" and not cancel["can_cancel"]
        assert (await api.post(f"{BASE}/cancel", json=request)).json()["status"] == "cancel_pending"
        assert broker.manage_canceled == [800]
        broker.open_orders.clear()
        assert (await api.get(f"{BASE}/{pid}")).json()["active"]["status"] == "cancel_pending"
        broker.observations[status["order_ref"]] = OptionExitObservation(order_id=800, status="Cancelled", filled=0)
        assert (await api.get(f"{BASE}/{pid}")).json()["active"]["status"] == "canceled"


async def test_draft_and_quote_changes_fail_before_registration(spread_management):
    db, broker, engine, pid = spread_management
    async with client(engine) as api:
        _, request = await confirmed(api, pid)
        broker.move_quote = True
        assert (await api.post(f"{BASE}/submit", json=request)).status_code == 409
        broker.move_quote = False
        broker.metadata_by_conid[9001].pop("min_tick")
        assert (await api.post(f"{BASE}/preview", json={key: request[key] for key in ("plan_id", "quantity", "limit_price")})).status_code == 409
        broker.paper = False
        assert not (await api.get(f"{BASE}/{pid}")).json()["available"]
        assert (await api.post(f"{BASE}/submit", json=request)).status_code == 409
    assert len(await db.engine_plan_orders(pid)) == 1 and not broker.manage_sent


async def test_confirmation_expiring_during_read_does_not_claim(spread_management):
    db, broker, engine, pid = spread_management
    service = OptionManagementService(engine)
    async with client(engine) as api:
        _, request = await confirmed(api, pid)
        prepare = service._prepare

        async def wait_through_ttl(request, account):
            result = await prepare(request, account)
            engine.now = lambda: NOW + timedelta(seconds=31)
            return result

        service._prepare = wait_through_ttl
        from models.option_management import ConfirmedOptionExit
        from services.plan_store import PlanConflict
        with pytest.raises(PlanConflict, match="expired during"):
            await service.submit_option_exit(ConfirmedOptionExit.model_validate(request))
    assert len(await db.engine_plan_orders(pid)) == 1 and not broker.manage_sent


async def test_managed_spread_fills_use_one_unit_with_two_signed_legs_and_fees(spread_management):
    db, broker, engine, pid = spread_management
    async with client(engine) as api:
        _, request = await confirmed(api, pid, qty=2, limit="1.70")
        result = (await api.post(f"{BASE}/submit", json=request)).json()
        ref = result["order_ref"]
        await fill(db, ref, 28812380, "SLD", "2.50", kind="BAG", fee="1", at=NOW - timedelta(seconds=2))
        await fill(db, ref, 9001, "SLD", 5, at=NOW - timedelta(seconds=2))
        await fill(db, ref, 9002, "BOT", "2.50", at=NOW - timedelta(seconds=2))
        broker.positions = [position(9001, 1), position(9002, -1)]
        broker.observations[ref] = OptionExitObservation(order_id=800, status="Submitted", filled=1)
        status = (await api.get(f"{BASE}/{pid}")).json()["active"]
        assert status["status"] == "partially_filled" and status["filled_quantity"] == 1
        await fill(db, ref, 9001, "SLD", 4)
        broker.positions = [position(9002, -1)]
        broker.observations[ref] = OptionExitObservation(order_id=800, status="Filled", filled=2)
        broker.open_orders.clear()
        assert (await api.get(f"{BASE}/{pid}")).json()["active"]["status"] == "uncertain"
        unresolved = (await engine.reconcile())["trades"][0]
        assert unresolved["status"] == "unresolved" and unresolved["net_realized"] is None

        await fill(db, ref, 9002, "BOT", "2.25")
        broker.positions = []
        assert (await api.get(f"{BASE}/{pid}")).json()["active"]["status"] == "filled"
        final = (await engine.reconcile())["trades"][0]
        assert final["status"] == "closed" and Decimal(final["net_realized"]) == 22


@pytest.mark.parametrize("shared_exchange", [True, False])
async def test_adapter_sends_one_direct_sell_bag_or_refuses_to_route(shared_exchange):
    adapter, ib = _mock_spread_adapter()
    now = datetime.now(timezone.utc)
    ib.positions.return_value = [NS(contract=Contract(conId=cid, secType="OPT"), account="DU12345", position=qty)
                                 for cid, qty in ((9001, 2), (9002, -2))]
    ib.reqContractDetailsAsync = AsyncMock(side_effect=lambda spec: [
        NS(contract=Contract(conId=spec.conId, secType="OPT", currency="USD", multiplier="100"),
           validExchanges="SMART,CBOE" if shared_exchange or spec.conId == 9001 else "SMART,BOX")
    ])
    adapter.get_quote = AsyncMock(side_effect=lambda cid, **_: QuoteSnapshot(
        bid=7 if cid == 9001 else 3, ask=7.1 if cid == 9001 else 3.1, market_data_type="live", received_at=now,
    ))
    terms = {"contract_ids": [9001, 9002], "symbol": "SPX", "open_quantity": 2, "quantity": 1,
             "exchange": "CBOE", "limit_price": "4.00", "bid": "3.9", "ask": "4.1",
             "order_ref": "ORBIT:P2:test:1:option-exit-unique", "confirmation_expires_at": (now + timedelta(seconds=30)).isoformat()}
    if not shared_exchange:
        with pytest.raises(TwsPlaceOrderGuardError, match="no_common_direct_option_exchange"):
            await adapter.submit_managed_option_exit(terms, "DU12345")
        ib.placeOrder.assert_not_called()
        return
    await adapter.submit_managed_option_exit(terms, "DU12345")
    ib.placeOrder.assert_called_once()
    contract, order = ib.placeOrder.call_args.args
    assert contract.secType == "BAG" and contract.exchange == "CBOE"
    assert [(leg.conId, leg.action, leg.ratio, leg.exchange) for leg in contract.comboLegs] == [
        (9001, "BUY", 1, "CBOE"), (9002, "SELL", 1, "CBOE"),
    ]
    assert (order.action, order.orderType, order.tif, order.lmtPrice, order.totalQuantity) == ("SELL", "LMT", "DAY", 4.0, 1)
    assert not order.smartComboRoutingParams
    ib.openTrades.return_value = [NS(order=order, contract=contract, orderStatus=NS(status="Submitted"))]
    with pytest.raises(TwsPlaceOrderGuardError, match="use_managed_option_cancel"):
        adapter.cancel_working_order(order.orderId, reducing=True)
    with pytest.raises(TwsPlaceOrderGuardError, match="use_managed_option_cancel"):
        adapter.cancel_engine_order(order.orderId, expected_order_ref=order.orderRef)
    ib.cancelOrder.assert_not_called()


async def test_standalone_management_does_not_block_prior_exit_until_order_is_pending(tmp_path):
    db = DatabaseService(str(tmp_path / "single-option-management.db"))
    await db.initialize()
    try:
        broker = ManagedBroker()
        pid, ref = await seed(db, option_draft(20), fills=False)
        await fill(db, ref, 20, "BOT", 4)
        held = position(20, 1)
        held.expiry = "20261218"
        broker.positions = [held]
        async with client(PlanEngine(db, broker, now=lambda: NOW)) as api:
            _, request = await confirmed(api, pid, limit="4.15")
            assert not broker.manage_sent
            result = (await api.post(f"{BASE}/submit", json=request)).json()
            assert result["status"] == "working" and broker.manage_sent[0]["contract_ids"] == [20]
            assert (await api.post(f"/engine/live/trades/{pid}/exit")).status_code == 409
            assert (await api.post("/engine/live/holdings/20/close")).status_code == 409
            assert not broker.exited
    finally:
        await db.close()
