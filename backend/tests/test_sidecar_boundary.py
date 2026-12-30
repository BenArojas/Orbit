"""Critical promises: only the desktop mutates; real accounts never receive orders."""
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from main import app
from services.tws_broker_adapter import TwsBrokerAdapter, TwsPlaceOrderGuardError
from services.db import DatabaseService
from services.plan_engine import PlanEngine
from tests.test_plan_engine import DRAFT, NOW, client as engine_client
from tests.test_plan_engine import Broker
from sidecar_security import SESSION_HEADER, WS_PROTOCOL, legacy_order_route


MUTATIONS = """POST /indicators/compute
POST /watchlist/import-tickers
POST /watchlist/lists
DELETE /watchlist/lists/{watchlist_id}
POST /watchlist/{watchlist_id}/instruments
DELETE /watchlist/{watchlist_id}/instruments/{conid}
POST /rs/leaders/refresh/source
POST /rs/leaders/refresh/resolve
POST /rs/leaders/refresh
POST /rs/leaders/import
POST /rs/leaders/compute
POST /rs/ratings
POST /triggers/rules
PATCH /triggers/rules/{rule_id}
DELETE /triggers/rules/{rule_id}
POST /triggers/setup-plans
PATCH /triggers/setup-plans/{plan_id}
POST /triggers/setup-plans/{plan_id}/review
POST /triggers/setup-plans/{plan_id}/archive
POST /triggers/hits/{hit_id}/dismiss
POST /triggers/hits/{hit_id}/snooze
POST /triggers/templates
DELETE /triggers/templates/{template_id}
PUT /fibonacci/config
POST /fibonacci/lock
DELETE /fibonacci/locks/{conid}
DELETE /fibonacci/lock/{lock_id}
PUT /watchlist-config/{name}
DELETE /watchlist-config/{name}
PUT /settings/{key}
PUT /pulse-config
POST /pulse-config/reset
POST /drawings
PUT /drawings/{drawing_id}
DELETE /drawings/{drawing_id}
PUT /agent/settings
PUT /agent/key
DELETE /agent/key
POST /agent/brief
POST /agent/turn
POST /agent/turn/stream
POST /agent/turn/resume
POST /agent/critique
POST /agent/debrief
POST /agent/comparison/challenge
POST /agent/thesis/inspect
POST /agent/thesis/parse
POST /agent/thesis/propose
POST /agent/thesis/setup-draft
POST /agent/thesis/accept
POST /engine/size
POST /engine/chart-drafts/size
PUT /engine/chart-drafts/{draft_id}
DELETE /engine/chart-drafts/{draft_id}
POST /engine/plans
POST /engine/risk-preview
POST /engine/risk-revisions
POST /engine/plans/{plan_id}/revisions
POST /engine/plans/{plan_id}/prewarm
POST /engine/plans/{plan_id}/preview
POST /engine/analysis/batch
POST /engine/plans/{plan_id}/submit
POST /engine/plans/{plan_id}/cancel-entry
POST /engine/guardrails/check-armed
PUT /engine/guardrails
PUT /engine/playbooks
POST /engine/live/trades/{plan_id}/tighten
POST /engine/live/trades/{plan_id}/stop-to-entry
POST /engine/live/trades/{plan_id}/widen-preview
POST /engine/live/trades/{plan_id}/widen
POST /engine/live/trades/{plan_id}/fork
POST /engine/live/trades/{plan_id}/exit
POST /engine/live/trades/{plan_id}/cancel-remainder
POST /engine/live/flatten-orbit
POST /engine/live/option-exits/cancel
POST /engine/live/option-exits/preview
POST /engine/live/option-exits/submit
POST /engine/live/holdings/{conid}/close
POST /engine/live/holdings/{conid}/trim
POST /engine/live/holdings/{conid}/protect
POST /engine/live/holdings/{conid}/adopt
POST /engine/live/trades/{plan_id}/trailing-stop
POST /engine/live/trades/{plan_id}/trim
POST /engine/live/working-orders/{order_id}/cancel
POST /data/options/copilot/propose
POST /data/options/copilot/compare
POST /engine/scenarios
POST /engine/scenarios/{tree_id}/branches
DELETE /engine/scenarios/{tree_id}
POST /scanner/board
POST /scanner/evidence
POST /scanner/prices
POST /scanner/run
POST /engine/catalysts/batch
POST /engine/playbooks/presets
PUT /engine/playbooks/presets/{preset_id}
POST /engine/playbooks/presets/{preset_id}/activate
DELETE /engine/playbooks/presets/{preset_id}
PUT /engine/review/trades/{plan_id}/journal
POST /broker/connect
POST /broker/disconnect
POST /themes/refresh
POST /themes/custom
PUT /themes/custom/{theme_id}
DELETE /themes/custom/{theme_id}
POST /themes/trims
PUT /themes/thresholds"""


def test_desktop_session_covers_all_routes_and_streams():
    client = TestClient(app)  # No lifespan: never starts Gateway or opens user DB.
    headers = {SESSION_HEADER: app.state.session_secret}
    mutations = [
        (path, method.upper())
        for path, operations in app.openapi()["paths"].items()
        for method in operations if method in {"post", "put", "patch", "delete"}
    ]
    assert {f"{method} {path}" for path, method in mutations} == set(MUTATIONS.splitlines())
    for route_path, method in mutations:
        path = re.sub(r"\{[^}]+\}", "1", route_path)
        for credential in ({}, {SESSION_HEADER: "wrong-session"}):
            response = client.request(method, path, headers=credential, json={})
            assert response.status_code == 401, (method, path, response.status_code)
    for retired_order_path in (
        "/moonmarket/orders",
        "/execution-assistant/live/arm",
        "/execution-assistant/order-packages/place-live",
    ):
        assert legacy_order_route(retired_order_path)
        blocked = client.post(retired_order_path, headers=headers, json={})
        assert blocked.status_code == 403
        assert blocked.json()["error"] == "legacy_trading_disabled"

    assert client.get("/session/status", headers=headers).json() == {
        "authenticated": True, "paper_only": True,
    }
    assert client.get("/session/status", headers={SESSION_HEADER: "previous-launch"}).status_code == 401
    assert client.get("/session/status", headers={**headers, "Origin": "https://untrusted.example"}).status_code == 401
    assert client.get("/settings").status_code == 401
    assert client.get("/engine/chart-drafts").status_code == 401
    assert client.post("/mcp-server/mcp", headers=headers, json={}).status_code == 404
    preflight = client.options("/settings/example", headers={
        "Origin": "tauri://localhost", "Access-Control-Request-Method": "PUT",
        "Access-Control-Request-Headers": SESSION_HEADER,
    })
    assert preflight.status_code == 200
    assert client.get("/.well-known/agent.json").status_code == 200

    assert websocket_paths(app) == {"/ws", "/broker/ws"}
    verify_streams(client)


def websocket_paths(router):
    paths = set()
    for route in router.routes:
        if type(route).__name__ == "APIWebSocketRoute":
            paths.add(route.path)
        elif nested := getattr(route, "original_router", None):
            paths.update(websocket_paths(nested))
    return paths


def test_opt_in_latency_clock_retains_sidecar_auth(monkeypatch):
    client = TestClient(app)
    headers = {SESSION_HEADER: app.state.session_secret}
    clock = "/engine/latency/clock"
    watch = "/engine/plans/1/watch-stream?revision=1"
    monkeypatch.delenv("ORBIT_LATENCY_BENCHMARK", raising=False)
    assert client.get(clock, headers=headers).status_code == 404
    monkeypatch.setenv("ORBIT_LATENCY_BENCHMARK", "1")
    assert client.get(clock).status_code == client.get(watch).status_code == 401
    assert client.get(clock, headers={**headers, "Origin": "https://untrusted.example"}).status_code == 401
    assert client.get(clock, headers=headers).json()["monotonic_ms"] > 0


def verify_streams(client):
    for path in ("/ws", "/broker/ws"):
        for protocols in ([], [WS_PROTOCOL, "wrong-session"]):
            with pytest.raises(WebSocketDisconnect):
                with client.websocket_connect(path, subprotocols=protocols):
                    pytest.fail("Unauthenticated stream accepted")
        # URL credentials are not an alternative authentication mechanism.
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"{path}?token=not-a-header"):
                pytest.fail("Query credential accepted")

    adapter = SimpleNamespace(
        is_connected=lambda: False,
        stream_register_socket=lambda ws: None,
        stream_cleanup=lambda ws: None,
    )
    previous = getattr(app.state, "tws_adapter", None)
    app.state.tws_adapter = adapter
    try:
        with client.websocket_connect("/broker/ws", subprotocols=[WS_PROTOCOL, app.state.session_secret]) as ws:
            assert ws.receive_json() == {"type": "tws_stream_status", "connected": False}
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(
                "/broker/ws", subprotocols=[WS_PROTOCOL, app.state.session_secret],
                headers={"Origin": "https://untrusted.example"},
            ):
                pytest.fail("Foreign origin stream accepted")
        with client.websocket_connect("/ws", subprotocols=[WS_PROTOCOL, app.state.session_secret]) as ws:
            assert ws.receive_json()["type"] == "connection_status"
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/execution-assistant/ws", subprotocols=[WS_PROTOCOL, app.state.session_secret]):
                pytest.fail("Retired socket accepted")
    finally:
        app.state.tws_adapter = previous


@pytest.mark.parametrize("port,accounts,connected,expected", [
    (4002, ["DU12345"], True, 200),
    (7497, ["DU12345"], True, 200),
    (4002, ["DUQ12345"], True, 200),
    (4001, ["U12345"], True, 200),
    (7496, ["U12345"], True, 200),
    (4001, ["DU12345"], True, 409),
    (7496, ["DU12345"], True, 409),
    (4002, ["U12345"], True, 409),
    (4002, [], True, 409),
    (4002, ["DU12345", "U12345"], True, 409),
    (4002, ["DU12345", "DU67890"], True, 409),
    (4001, ["U12345", "U67890"], True, 409),
    (4002, ["DU-not-an-account"], True, 409),
    (4002, ["DUQR12345"], True, 409),
    (4002, ["du12345"], True, 409),
    (4002, ["DUQ"], True, 409),
    (4002, ["DU12345"], False, 409),
])
async def test_paper_order_identity_at_real_api_boundary(port, accounts, connected, expected, tmp_path):
    adapter = TwsBrokerAdapter()
    broker = MagicMock()
    broker.isConnected.return_value = connected
    broker.managedAccounts.return_value = accounts
    broker.openTrades.return_value = []
    broker.client.getReqId.side_effect = iter(range(100, 200))
    broker.placeOrder.side_effect = lambda _contract, order: SimpleNamespace(
        order=order, orderStatus=SimpleNamespace(status="PreSubmitted"), advancedError="",
    )
    adapter._ib = broker
    adapter._state = "connected"
    adapter._connected_port = port
    fixture = Broker()
    adapter.get_quote = fixture.get_quote
    adapter.contract_metadata = fixture.contract_metadata
    adapter.entry_account_snapshot = fixture.entry_account_snapshot
    adapter.refresh_open_orders = AsyncMock()
    adapter.get_reconciliation = lambda: SimpleNamespace(positions=[], open_orders=[])
    db = DatabaseService(str(tmp_path / "paper.db"))
    await db.initialize()
    try:
        async with engine_client(PlanEngine(db, adapter, now=lambda: NOW)) as client:
            plan = (await client.post("/engine/plans", json=DRAFT)).json()
            response = await client.post(f"/engine/plans/{plan['id']}/submit", json={
                "revision": 1, "idempotency_key": "identity-check", "confirmed_hold": True,
            })
        assert response.status_code == expected, response.json()
        if expected == 200:
            assert broker.placeOrder.call_count > 0
            assert all(call.args[1].account == accounts[0] for call in broker.placeOrder.call_args_list)
        else:
            broker.placeOrder.assert_not_called()
        if expected == 200:
            wrong_mode = "live" if port in (4002, 7497) else "paper"
            with pytest.raises(TwsPlaceOrderGuardError, match="account_mode_mismatch"):
                adapter._ensure_order_mutation_allowed(mode=wrong_mode)
    finally:
        await db.close()
