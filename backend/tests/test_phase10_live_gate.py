"""Phase 10 live-account gate: strict port+prefix parity, account isolation, and D14/D15 policy."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from services.db import DatabaseService
from services.plan_engine import PlanEngine
from services.tws_broker_adapter import TwsBrokerAdapter
from services.tws_errors import TwsPlaceOrderGuardError
from tests.test_plan_engine import Broker, DRAFT, NOW, client as engine_client


def _wired_adapter(port: int, accounts: list[str], *, connected: bool = True):
    adapter = TwsBrokerAdapter()
    broker = MagicMock()
    broker.isConnected.return_value = connected
    broker.managedAccounts.return_value = accounts
    broker.openTrades.return_value = []
    broker.positions.return_value = []
    broker.client.getReqId.side_effect = iter(range(200, 300))
    broker.placeOrder.side_effect = lambda _contract, order: SimpleNamespace(
        order=order, orderStatus=SimpleNamespace(status="PreSubmitted"), advancedError="",
    )
    adapter._ib = broker
    adapter._state = "connected" if connected else "disconnected"
    adapter._connected_port = port
    fixture = Broker()
    adapter.get_quote = fixture.get_quote
    adapter.contract_metadata = fixture.contract_metadata
    adapter.entry_account_snapshot = fixture.entry_account_snapshot
    adapter.refresh_open_orders = AsyncMock()
    adapter.get_reconciliation = lambda: SimpleNamespace(positions=[], open_orders=[])
    return adapter, broker


@pytest.mark.parametrize("port,accounts,connected,expected,mode", [
    (4001, ["U123456"], True, 200, "live"),
    (7496, ["U987654"], True, 200, "live"),
    (4002, ["DU123456"], True, 200, "paper"),
    (7497, ["DUQ123456"], True, 200, "paper"),
    (4001, ["DU123456"], True, 409, "unknown"),
    (7496, ["DU123456"], True, 409, "unknown"),
    (4002, ["U123456"], True, 409, "unknown"),
    (7497, ["U123456"], True, 409, "unknown"),
    (4001, ["U123456", "U654321"], True, 409, "unknown"),
    (4001, ["U123456", "DU123456"], True, 409, "unknown"),
    (4001, [], True, 409, "unknown"),
    (4001, ["u123456"], True, 409, "unknown"),
    (4001, ["U-bad"], True, 409, "unknown"),
    (9999, ["U123456"], True, 409, "unknown"),
    (4001, ["U123456"], False, 409, "unknown"),
])
async def test_phase10_live_and_paper_identity_matrix(port, accounts, connected, expected, mode, tmp_path):
    adapter, broker = _wired_adapter(port, accounts, connected=connected)
    assert adapter.account_mode() == mode
    assert adapter.get_status(True).account_mode == mode
    db = DatabaseService(str(tmp_path / "phase10.db"))
    await db.initialize()
    try:
        async with engine_client(PlanEngine(db, adapter, now=lambda: NOW)) as api:
            plan = (await api.post("/engine/plans", json=DRAFT)).json()
            response = await api.post(f"/engine/plans/{plan['id']}/submit", json={
                "revision": 1, "idempotency_key": f"p10-{port}", "confirmed_hold": True,
            })
        assert response.status_code == expected, response.json()
        if expected == 200:
            assert broker.placeOrder.call_count > 0
            assert all(call.args[1].account == accounts[0] for call in broker.placeOrder.call_args_list)
        else:
            broker.placeOrder.assert_not_called()
    finally:
        await db.close()


async def test_phase10_paper_plan_cannot_submit_to_live_account_and_d14_d15_apply(tmp_path):
    adapter, broker = _wired_adapter(4002, ["DU123456"])
    db = DatabaseService(str(tmp_path / "isolation.db"))
    await db.initialize()
    try:
        async with engine_client(PlanEngine(db, adapter, now=lambda: NOW)) as api:
            plan = (await api.post("/engine/plans", json=DRAFT)).json()
            assert (await api.post(f"/engine/plans/{plan['id']}/preview", json={"revision": 1})).status_code == 200
            # Switch broker to a verified live account: paper-bound plan must be rejected.
            adapter._connected_port = 4001
            broker.managedAccounts.return_value = ["U123456"]
            crossed = await api.post(f"/engine/plans/{plan['id']}/submit", json={
                "revision": 1, "idempotency_key": "cross-account", "confirmed_hold": True,
            })
            assert crossed.status_code == 409
            broker.placeOrder.assert_not_called()

            # Fresh plan on live account still requires D14 confirmed_hold=True.
            live_plan = (await api.post("/engine/plans", json=DRAFT)).json()
            no_hold = await api.post(f"/engine/plans/{live_plan['id']}/submit", json={
                "revision": 1, "idempotency_key": "live-no-hold", "confirmed_hold": False,
            })
            assert no_hold.status_code == 422
            broker.placeOrder.assert_not_called()

            # D15: kill switch blocks new risk-adding live orders, while reducing stays permitted.
            adapter._kill_switch_active = True
            with pytest.raises(TwsPlaceOrderGuardError, match="kill_switch_active"):
                adapter._ensure_order_mutation_allowed(reducing=False)
            assert adapter._ensure_order_mutation_allowed(reducing=True) == "U123456"
            with pytest.raises(TwsPlaceOrderGuardError, match="account_mode_mismatch"):
                adapter._ensure_order_mutation_allowed(mode="paper", reducing=True)
    finally:
        await db.close()
