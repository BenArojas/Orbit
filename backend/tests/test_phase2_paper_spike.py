"""The diagnostic must not trade live accounts or close pre-existing positions."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from ib_async import Order
from services.tws_broker_adapter import TwsPlaceOrderGuardError

spec = importlib.util.spec_from_file_location("phase2_spike", Path(__file__).resolve().parents[2] / "scripts/check-phase2-paper.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


@pytest.mark.parametrize("case", ["live_account", "existing_position", "external_activity"])
async def test_paper_experiment_preserves_account_and_ownership_boundary(tmp_path, case):
    spike = module.PaperSpike(tmp_path / "evidence.jsonl")
    sent = []
    spike.ib.placeOrder = lambda *args: sent.append(args)
    spike.ib.cancelOrder = lambda *args: sent.append(args)
    spike.adapter.is_connected = lambda: True
    spike.contract = SimpleNamespace(conId=42)
    spike.ib.positions = lambda: [SimpleNamespace(contract=spike.contract, position=10)]
    spike.ib.reqPositionsAsync = AsyncMock()
    spike.ib.reqExecutionsAsync = AsyncMock(return_value=[])
    spike.ib.openTrades = lambda: []
    if case == "live_account":
        spike.adapter._connected_port = 4002
        spike.ib.managedAccounts = lambda: ["U123456"]
        with pytest.raises(TwsPlaceOrderGuardError):
            spike.send(Order(action="BUY", orderType="MKT", totalQuantity=1), "test")
    elif case == "existing_position":
        await spike.cleanup()
    else:
        spike.owns_symbol = True
        with pytest.raises(RuntimeError, match="External SPY activity"):
            await spike.cleanup()
    assert sent == []
