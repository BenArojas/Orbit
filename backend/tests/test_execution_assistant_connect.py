"""
Public-boundary test for TWS connect/disconnect endpoints.

Critical promise: connection failure produces typed visible adapter_state,
not an unhandled 500 — the frontend always receives a structured response.
"""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from deps import get_tws_adapter
from routers.broker_connection import router as ea_router
from models.broker_connection import ReconciliationSummary, BrokerStatus


class _AdapterStub:
    """Fake adapter that simulates connect success or failure without ib_async."""

    def __init__(self, *, connect_succeeds: bool, api_server_available: bool = False) -> None:
        self._connect_succeeds = connect_succeeds
        self._api_server_available = api_server_available
        self._state = "not_initialized"

    async def connect(self, host: str, port: int, client_id: int) -> None:
        self.last_client_id = client_id
        self._state = "connected" if self._connect_succeeds else "error"

    async def disconnect(self) -> None:
        self._state = "disconnected"

    def is_connected(self) -> bool:
        return self._state == "connected"

    async def check_api_server(self) -> bool:
        return self.is_connected() or self._api_server_available

    def get_status(self, api_server_available: bool = False) -> BrokerStatus:
        return BrokerStatus(
            connected=self._state == "connected",
            adapter_state=self._state,  # type: ignore[arg-type]
            kill_switch_active=False,
            reconciliation_summary=ReconciliationSummary(),
            api_server_available=api_server_available,
        )


def _client(*, connect_succeeds: bool, api_server_available: bool = False) -> tuple[TestClient, _AdapterStub]:
    adapter = _AdapterStub(connect_succeeds=connect_succeeds, api_server_available=api_server_available)

    app = FastAPI()
    app.include_router(ea_router)
    app.dependency_overrides[get_tws_adapter] = lambda: adapter

    return TestClient(app), adapter


def test_connect_failure_returns_error_adapter_state():
    """A refused connection must surface as adapter_state='error', not HTTP 500."""
    client, _ = _client(connect_succeeds=False)
    r = client.post(
        "/broker/connect",
        json={"port": 4002},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["adapter_state"] == "error"
    assert body["connected"] is False


def test_api_server_available_surfaces_in_status():
    """api_server_available=True must appear in status even when adapter is not connected."""
    client, _ = _client(connect_succeeds=False, api_server_available=True)
    r = client.get("/broker/status")
    assert r.status_code == 200
    body = r.json()
    assert body["connected"] is False
    assert body["api_server_available"] is True


def test_disconnect_returns_disconnected_state():
    """Disconnect must return adapter_state='disconnected' immediately."""
    client, adapter = _client(connect_succeeds=True)
    client.post(
        "/broker/connect",
        json={"port": 4002},
    )
    assert adapter.last_client_id == 1
    r = client.post("/broker/disconnect")
    assert r.status_code == 200
    assert r.json()["adapter_state"] == "disconnected"
    assert r.json()["connected"] is False


def test_live_status_uses_the_adapter_port_and_clears_it_after_disconnect():
    from types import SimpleNamespace

    from services.tws_broker_adapter import TwsBrokerAdapter

    adapter = TwsBrokerAdapter()
    adapter._ib = SimpleNamespace(isConnected=lambda: True, positions=list, openTrades=list)
    adapter._state = "connected"
    adapter._connected_port = 7497
    assert adapter.get_status().connected_port == 7497

    adapter._state = "disconnected"
    assert adapter.get_status().connected_port is None
