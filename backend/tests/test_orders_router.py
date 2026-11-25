"""Retired order routes cannot dispatch, even with a desktop credential."""
import pytest
from fastapi.testclient import TestClient

from main import app
from sidecar_security import SESSION_HEADER


@pytest.mark.parametrize("method,path,status", [
    ("POST", "/moonmarket/orders", 403),
    ("POST", "/moonmarket/orders/preview", 403),
    ("POST", "/moonmarket/orders/DU12345/reply/reply-1", 403),
    ("PATCH", "/moonmarket/orders/U12345/1", 403),
    ("DELETE", "/moonmarket/orders/U12345/1", 403),
    ("POST", "/execution-assistant/live/arm", 403),
    ("POST", "/execution-assistant/order-packages/place-live", 403),
    ("POST", "/execution-assistant/order-packages/place-paper", 404),
    ("POST", "/execution-assistant/orders/override", 404),
    ("GET", "/trading-safety/order-action", 404),
    ("GET", "/orbit/session/mode", 404),
    ("GET", "/moonmarket/accounts", 404),
    ("GET", "/gateway/status", 404),
    ("GET", "/auth/status", 404),
])
def test_retired_routes_do_not_dispatch(method, path, status):
    client = TestClient(app)
    assert client.request(method, path, json={}).status_code == 401
    assert client.request(method, path, headers={SESSION_HEADER: app.state.session_secret}, json={}).status_code == status
    prefixes = ("/moonmarket", "/execution-assistant", "/trading-safety", "/orbit/session", "/gateway", "/auth")
    assert not any(route.startswith(prefixes) for route in app.openapi()["paths"])
