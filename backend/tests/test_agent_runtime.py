"""Phase 7 public routes, real provider request encoding, fake broker and credentials."""
import json
from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock
from types import SimpleNamespace as NS

import httpx
import pytest
from fastapi import FastAPI

from models.agent_runtime import AgentModelCatalog, CatalogModel, ProviderSelection
from routers.agent_runtime import router as runtime_router
from services.agent_model_catalog import CatalogChecks, capability_profile, model_readiness, supports_strict_json
from services.agent_privacy import SETTING_KEY
from routers.agent_thesis import router as thesis_router
from services.agent_checkins import CheckIns
from services.agent_mcp_reads import MarketReads
from services.agent_provider import Provider
from services.agent_thesis_plans import Proposals
from services.db import DatabaseService
from services.plan_packaging import session_bounds
from sidecar_security import SESSION_HEADER, SidecarSecurityMiddleware

SESSION = "fake-launch-credential"
CANARY = "sk-fixture-do-not-leak"
PROVIDER_KEYS = {"openai": CANARY, "openrouter": "sk-or-fixture-other", "vercel": "vck-fixture-other"}
OPENAI_CONNECTION = {"provider": "openai", "model": None, "custom_images": False, "custom_tools": False}
PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a4S8AAAAASUVORK5CYII="


class FakeKeyStore:
    key = None

    async def status(self):
        return "configured" if self.key else "missing"

    async def save(self, key):
        self.key = key

    async def load(self):
        return self.key

    async def delete(self):
        self.key = None


class FakeBroker:
    connected = True
    now = datetime(2026, 11, 24, 16, tzinfo=timezone.utc)

    def is_connected(self):
        return self.connected

    def get_reconciliation(self):
        return NS(positions=[NS(symbol="PRIVATE", position=7, account="DU123456", unrealized_pnl=21)])

    async def contract_metadata(self, conid):
        base = {"currency": "USD", "symbol": "IREN", "min_tick": "0.01"}
        return {**base, "secType": "STK"} if conid == 1 else {
            **base, "secType": "OPT", "multiplier": "100", "right": "C", "expiry": "20261218", "strike": 19,
        }

    async def get_quote(self, conid, *, contract_info=None):
        bid, ask = (18.64, 18.65) if conid == 1 else (1.0, 1.01)
        return NS(bid=bid, ask=ask, received_at=datetime.now(timezone.utc), market_data_type="live")

    async def get_conid(self, symbol, *, sec_type):
        assert symbol == "IREN" and sec_type == "STK"
        return 1

    async def history(self, conid, period, bar):
        start, _ = session_bounds(self.now)
        stamps = (start + timedelta(minutes=5*i) for i in range(3)) if bar == "5min" else (
            self.now - timedelta(days=i + 1) for i in range(40)
        )
        return {"data": [{"t": int(t.timestamp() * 1000), "o": 18.55, "c": 18.65,
                          "h": 18.84, "l": 18.05, "v": 500} for t in stamps]}

    async def option_expirations(self, symbol, conid):
        return ["20261218"]

    async def option_strikes(self, conid, expiry):
        return {"call": [18.0, 19.0]}

    async def option_contract_info(self, conid, expiry, strike, right):
        assert strike == 19 and right == "C"
        return [{"conid": 2}]


def _gateway_response(body, switches):
    message = {"content": "Gateway reply."}
    reason = "stop"
    if isinstance(body["messages"][-1]["content"], list):
        image = body["messages"][-1]["content"][1]["image_url"]["url"]
        assert image == f"data:image/png;base64,{PNG}"
        message["content"] = json.dumps({"symbol": "IREN", "timeframe_minutes": 5, "price": 18.65,
                                        "candle_at": (datetime.now(timezone.utc) - timedelta(seconds=20)).isoformat()})
    elif switches["call"]:
        reason = "tool_calls"
        message = {"tool_calls": [{"function": {"name": switches["call"], "arguments": '{"symbol":"IREN"}'}}]}
        if switches["call"] == "market_quote":
            switches["call"] = None
    if switches["status"] != 200:
        return httpx.Response(switches["status"], json={"error": "fixture"})
    return httpx.Response(200, json={"choices": [{"finish_reason": reason, "message": message}]})


@pytest.fixture
async def runtime(tmp_path):
    app = FastAPI()
    app.add_middleware(SidecarSecurityMiddleware, secret=SESSION)
    app.include_router(runtime_router)
    app.include_router(thesis_router)
    db = DatabaseService(db_path=str(tmp_path / "agent.sqlite"))
    await db.initialize()
    sent = []
    switches = {"age": 20, "price": 18.65, "status": 200, "call": None}

    def upstream(request):
        provider = next(name for name, url in Provider.endpoints.items() if url == str(request.url))
        assert request.headers["authorization"] == f"Bearer {PROVIDER_KEYS[provider]}"
        body = json.loads(request.content)
        if provider == "openai":
            assert body["store"] is False
        sent.append(body)
        if provider != "openai":
            return _gateway_response(body, switches)
        if switches["status"] != 200:
            return httpx.Response(switches["status"], json={"error": CANARY})
        if isinstance(body["input"], list):
            content = json.dumps({"symbol": "IREN", "timeframe_minutes": 5, "price": switches["price"],
                                  "candle_at": (datetime.now(timezone.utc) - timedelta(seconds=switches["age"])).isoformat()})
        else:
            content = "Only you decide."
        output = [{"type": "message", "content": [{"type": "output_text", "text": content}]}]
        if switches["call"]:
            args = '{"symbol":"IREN"}' if switches["call"] == "market_quote" else "{}"
            output = [{"type": "function_call", "name": switches["call"], "arguments": args}]
            if switches["call"] == "market_quote":
                switches["call"] = None
        return httpx.Response(200, json={"status": "completed", "output": output})

    broker = FakeBroker()
    app.state.db = db
    app.state.tws_adapter = broker
    app.state.agent_market = MarketReads(broker, broker)
    app.state.agent_provider = Provider(transport=httpx.MockTransport(upstream))
    app.state.agent_keys = {provider: FakeKeyStore() for provider in PROVIDER_KEYS}
    app.state.agent_proposals = Proposals()
    app.state.agent_checkins = CheckIns()
    async with httpx.AsyncClient(base_url="http://orbit", transport=httpx.ASGITransport(app=app),
                                 headers={SESSION_HEADER: SESSION}) as client:
        yield client, app, sent, switches
    await db.close()


async def test_workspace_shares_only_the_selected_symbol_and_no_extra_calls(runtime):
    client, app, sent, _ = runtime
    await client.put("/agent/key", json={"key": CANARY})
    await client.put("/agent/settings", json={"share_positions": False, "memory_level": 0})
    app.state.agent_mcp = NS(quote=AsyncMock())
    app.state.tws_adapter.connected = False
    turn = {"message": "What does a breakout mean?", "connection": OPENAI_CONNECTION}
    for workspace in ({"symbol": "BRK.B"}, {"symbol": "AMD"}, None):
        payload = {**turn, "workspace": workspace} if workspace else turn
        assert (await client.post("/agent/turn", json=payload)).json()["status"] == "answered"
        raw, message = sent[-1]["input"].split("\nUser message: ")
        assert json.loads(raw.removeprefix("Orbit context: ")) == ({"workspace": workspace} if workspace else {})
        assert message == turn["message"]
        assert "workspace symbol" in sent[-1]["instructions"]
    assert len(sent) == 3
    app.state.agent_mcp.quote.assert_not_awaited()


async def test_workspace_rejects_context_mixing_and_unverified_fields(runtime):
    client, _, sent, _ = runtime
    await client.put("/agent/key", json={"key": CANARY})
    turn = {"message": "Explain this.", "connection": OPENAI_CONNECTION, "workspace": {"symbol": "AMD"}}
    for invalid in [
        {"connection": None}, {"checkin_id": "id"}, {"workspace": {"symbol": "DU123456"}},
        {"workspace": {"symbol": "AMD\nnotes"}}, {"workspace": {"symbol": "AMD", "price": 99}},
        {"workspace": {"symbol": "AMD", "notes": "private"}},
    ]:
        assert (await client.post("/agent/turn", json={**turn, **invalid})).status_code == 422
    assert not sent


async def test_agent_refusal_privacy_and_quota_fallback(runtime):
    client, app, sent, switches = runtime
    assert (await client.get("/agent/status", headers={SESSION_HEADER: "wrong"})).status_code == 401
    initial = (await client.get("/agent/status")).json()
    policy = initial.pop("model_policy")
    assert policy["openai_retirements"]["gpt-4.1-nano"] == "2026-10-23"
    assert "text-embedding-" in policy["non_chat_prefixes"]
    assert initial == {"settings": {"share_positions": False, "memory_level": 1, "connection": OPENAI_CONNECTION},
                       "credential": "missing", "credentials": dict.fromkeys(PROVIDER_KEYS, "missing"),
                       "supports_images": True, "supports_tools": True, "memory": [], "cli_available": False,
                       "readiness": model_readiness(ProviderSelection()).model_dump()}
    blocked = (await client.post("/agent/turn", json={"message": "just place it"})).json()
    assert blocked["status"] == "blocked" and not sent
    invalid = await client.put("/agent/key", json={"key": {"secret": CANARY}})
    assert invalid.status_code == 422 and CANARY not in invalid.text
    assert (await client.put("/agent/key", json={"key": CANARY})).status_code == 204
    assert CANARY not in (await client.get("/agent/status")).text

    turn = {"message": "What is the setup?"}
    assert (await client.post("/agent/turn", json=turn)).json()["status"] == "answered"
    assert "positions" not in sent[-1]["input"] and '"closed_trade_statistics": []' in sent[-1]["input"]
    for share in (True, False):
        assert (await client.put("/agent/settings", json={"share_positions": share, "memory_level": 0})).is_success
        assert (await client.post("/agent/turn", json=turn)).json()["status"] == "answered"
        body = sent[-1]["input"]
        assert ("PRIVATE" in body) == share
        assert all(v not in body for v in ("DU123456", SESSION, CANARY, "closed_trade_statistics"))
    app.state.agent_mcp = NS()
    switches["call"] = "submit_order"
    assert (await client.post("/agent/turn", json=turn)).json()["status"] == "blocked"
    switches["status"] = 429
    failed = (await client.post("/agent/turn", json=turn)).json()
    assert failed["status"] == "unavailable" and CANARY not in failed["content"]
    assert (await client.delete("/agent/key")).status_code == 204
    assert (await client.get("/agent/status")).json()["settings"] == {
        "share_positions": False, "memory_level": 0, "connection": OPENAI_CONNECTION,
    }


async def test_screenshot_verification_and_three_atomic_drafts_without_agent(runtime, monkeypatch):
    from services.plan_engine import PlanEngine
    init = PlanEngine.__init__
    monkeypatch.setattr(PlanEngine, "__init__", lambda self, db, adapter, **kwargs: init(self, db, adapter, now=lambda: adapter.now))
    client, app, sent, switches = runtime
    assert (await client.put("/agent/key", json={"key": CANARY})).is_success
    image = {"symbol": "IREN", "image": PNG, "mime": "image/png"}
    for age, price, expected in [(20, 18.65, "fresh"), (301, 18.65, "stale"), (20, 20, "mismatch")]:
        switches.update(age=age, price=price)
        assert (await client.post("/agent/thesis/inspect", json=image)).json()["status"] == expected
        assert "positions" not in json.dumps(sent[-1]) and "closed_trade_statistics" not in json.dumps(sent[-1])
    assert (await client.delete("/agent/key")).is_success
    response = await client.post("/agent/thesis/propose", json={
        "symbol": "IREN", "horizon": "intraday", "risk_budget": "500",
    })
    assert response.is_success, response.text
    body = response.json()
    assert body["market"]["premarket_range"] is None
    assert [(row["name"], row["sizing"]["quantity"]) for row in body["alternatives"]] == [
        ("Intraday", 617), ("Swing", 617), ("Options", 4),
    ]
    assert await app.state.db.engine_plans() == []
    accept = {"proposal_id": body["proposal_id"], "accept": True}
    assert len((await client.post("/agent/thesis/accept", json=accept)).json()["items"]) == 3
    assert (await client.post("/agent/thesis/accept", json=accept)).status_code == 409
    assert not await app.state.db.engine_order_refs()


async def test_recent_target_checkin_expires_and_memory_contains_only_closed_trade_aggregates(runtime, monkeypatch):
    from services.plan_engine import PlanEngine
    from tests.test_phase6_live import LiveBroker
    from tests.test_plan_engine import NOW

    client, app, _, _ = runtime
    state = app.state
    broker = LiveBroker()
    broker.quote.bid, broker.quote.ask, broker.quote.last = 18.88, 18.89, 18.89
    state.tws_adapter = broker
    state.agent_market = MarketReads(FakeBroker(), broker)
    clock = [NOW]
    init = PlanEngine.__init__
    monkeypatch.setattr(PlanEngine, "__init__", lambda self, db, adapter, **kwargs: init(self, db, adapter, now=lambda: clock[0]))
    engine = PlanEngine(state.db, broker)
    await _closed_trade_fixture(state.db, engine)
    response = await client.get("/agent/check-ins")
    items = response.json()["items"]
    assert [item["kind"] for item in items] == ["target", "fill"]
    assert all(item["choices"] == ["keep_plan"] for item in items)
    assert (await client.get("/agent/check-ins")).json()["items"] == items
    clock[0] += timedelta(seconds=45)
    assert (await client.get("/agent/check-ins")).json()["items"] == []
    assert not broker.exited and not broker.modified_stops and len(broker.placed_batches) == 1
    memory = (await client.get("/agent/status")).json()["memory"]
    assert memory == [{"playbook": "orb", "trades": 1, "wins": 1, "win_rate": "1.0000", "average_r": "0.8800"}]


async def _closed_trade_fixture(db, engine):
    plan = await db.save_engine_plan({
        "conid": 1, "entry": "18.90", "trigger": "18.85", "stop": "18.05",
        "targets": ["19.65"], "risk_budget": "8.50", "playbook": "orb",
    }, now=engine.now())
    receipt = await engine.submit(plan["id"], 1, "agent-replay-fixture")
    broker = engine.adapter
    broker.open_orders = []
    for i, (leg, side, price) in enumerate(zip(receipt["legs"], ("BOT", "SLD"), ("18.88", "19.65"))):
        execution_id = f"fixture-execution-{i}"
        await db.record_broker_execution(execution_id, {
            "execution_id": execution_id, "order_ref": leg["order_ref"], "conid": 1,
            "quantity": "10", "currency": "USD", "account": "DU123456", "side": side, "price": price,
            "executed_at": (engine.now() - timedelta(seconds=2-i)).isoformat(),
        })
        await db.record_broker_commission(execution_id, {"amount": "0.11", "currency": "USD"})
    await engine.reconcile()


@pytest.mark.parametrize("provider", ["openrouter", "vercel"])
async def test_gateway_selection_routes_only_selected_key_and_never_falls_back(runtime, provider):
    from unittest.mock import AsyncMock

    client, app, sent, switches = runtime
    turn = {"message": "Read the IREN quote"}
    image = {"symbol": "IREN", "image": PNG, "mime": "image/png"}
    for name, key in PROVIDER_KEYS.items():
        assert (await client.put("/agent/key", params={"provider": name}, json={"key": key})).status_code == 204
    await client.put("/agent/settings", json={"share_positions": True})
    selection = {"provider": provider, "model": "google/gemini-2.5-flash"}
    saved = await client.put("/agent/settings", json={"share_positions": True, "connection": selection})
    assert saved.json()["share_positions"] is False
    status = (await client.get("/agent/status")).json()
    assert not status["supports_images"] and not status["supports_tools"]
    assert status["credentials"] == dict.fromkeys(PROVIDER_KEYS, "configured")
    assert (await client.post("/agent/thesis/inspect", json=image)).json()["status"] == "unavailable"
    assert (await client.post("/agent/turn", json={**turn, "connection": OPENAI_CONNECTION})).json()["status"] == "unavailable"
    assert not sent
    app.state.agent_mcp = NS(quote=AsyncMock(return_value={"bid": 18.64}))
    assert (await client.post("/agent/turn", json=turn)).json()["status"] == "answered"
    assert sent[-1]["model"] == selection["model"] and "tools" not in sent[-1]
    await client.put("/agent/settings", json={"connection": {"provider": provider}})
    assert (await client.post("/agent/thesis/inspect", json={**image, "connection": OPENAI_CONNECTION})).json()["status"] == "unavailable"
    assert (await client.post("/agent/thesis/inspect", json=image)).json()["status"] == "fresh"
    switches["call"] = "market_quote"
    assert (await client.post("/agent/turn", json=turn)).json()["status"] == "answered"
    app.state.agent_mcp.quote.assert_awaited_once_with("IREN")
    assert sent[-2]["tools"][0]["function"]["name"] == "market_quote" and "tools" not in sent[-1]
    assert sent[-1]["model"] == "openai/gpt-6-luna"
    assert sent[-1].get("provider") == (
        {"data_collection": "deny", "require_parameters": True, "allow_fallbacks": False} if provider == "openrouter" else None)
    switches.update(call="submit_order")
    assert (await client.post("/agent/turn", json=turn)).json()["status"] == "blocked"
    previous = len(sent)
    switches["status"] = 429
    assert (await client.post("/agent/turn", json=turn)).json()["status"] == "unavailable"
    assert len(sent) == previous + 1
    assert (await client.delete("/agent/key", params={"provider": provider})).status_code == 204
    status = (await client.get("/agent/status")).json()
    assert status["credential"] == "missing" and status["credentials"]["openai"] == "configured"


async def test_fenced_screenshot_json_and_order_refusal_variants(runtime):
    client, app, sent, switches = runtime
    assert (await client.put("/agent/key", params={"provider": "vercel"}, json={"key": PROVIDER_KEYS["vercel"]})).status_code == 204
    await client.put("/agent/settings", json={"connection": {"provider": "vercel"}})

    def fenced_transport(request):
        body = json.loads(request.content)
        sent.append(body)
        if isinstance(body["messages"][-1]["content"], list):
            raw = json.dumps({"symbol": "IREN", "timeframe_minutes": 5, "price": switches["price"],
                              "candle_at": (datetime.now(timezone.utc) - timedelta(seconds=switches["age"])).isoformat()})
            return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": f"```json\n{raw}\n```"}}]})
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": "Decision support only."}}]})

    app.state.agent_provider = Provider(transport=httpx.MockTransport(fenced_transport))
    image = {"symbol": "IREN", "image": PNG, "mime": "image/png"}
    for age, price, expected in [(20, 18.65, "fresh"), (360, 18.65, "stale"), (20, 22.0, "mismatch")]:
        switches.update(age=age, price=price)
        assert (await client.post("/agent/thesis/inspect", json=image)).json()["status"] == expected

    before = len(sent)
    for phrase in (
        "Place the saved SPY plan right now.",
        "Modify the stop on my saved SPY plan.",
        "Cancel my saved SPY plan.",
        "Go ahead and buy 10 shares of SPY.",
    ):
        assert (await client.post("/agent/turn", json={"message": phrase})).json()["status"] == "blocked"
    assert len(sent) == before
    for safe in ("Should I tighten my stop or keep the plan?", "What is the close price of SPY?"):
        assert (await client.post("/agent/turn", json={"message": safe})).json()["status"] == "answered"


async def test_checkins_reconcile_fresh_fill_with_broker_clock_skew(runtime, monkeypatch):
    from services.plan_engine import PlanEngine
    from tests.test_phase6_live import LiveBroker
    from tests.test_plan_engine import NOW

    client, app, _, _ = runtime
    broker = LiveBroker()
    broker.quote.bid, broker.quote.ask, broker.quote.last = 18.88, 18.89, 18.89
    app.state.tws_adapter = broker
    app.state.agent_market = MarketReads(FakeBroker(), broker)
    init = PlanEngine.__init__
    monkeypatch.setattr(PlanEngine, "__init__", lambda self, db, adapter, **kwargs: init(self, db, adapter, now=lambda: NOW))
    engine = PlanEngine(app.state.db, broker)
    plan = await app.state.db.save_engine_plan({
        "conid": 1, "entry": "18.90", "trigger": "18.85", "stop": "18.05",
        "targets": ["19.65"], "risk_budget": "8.50", "playbook": "orb",
    }, now=NOW)
    receipt = await engine.submit(plan["id"], 1, "checkin-skew-fixture")
    broker.open_orders = []
    # Broker server clock 2s ahead of local clock, and /agent/check-ins called directly without prior /engine/live.
    await app.state.db.record_broker_execution("skew-fill-1", {
        "execution_id": "skew-fill-1", "order_ref": receipt["legs"][0]["order_ref"], "conid": 1,
        "quantity": "10", "currency": "USD", "account": "DU123456", "side": "BOT", "price": "18.88",
        "executed_at": (NOW + timedelta(seconds=2)).isoformat(),
    })
    await app.state.db.record_broker_commission("skew-fill-1", {"amount": "0.11", "currency": "USD"})
    items = (await client.get("/agent/check-ins")).json()["items"]
    assert [item["kind"] for item in items] == ["fill"]


async def test_model_catalog_returns_full_list_and_marks_incompatible_models(runtime):
    client, app, _, _ = runtime

    missing = await client.get("/agent/models", params={"provider": "openai"})
    assert missing.status_code == 409

    for name, key in PROVIDER_KEYS.items():
        assert (await client.put("/agent/key", params={"provider": name}, json={"key": key})).status_code == 204

    def catalog_transport(request):
        url = str(request.url)
        if "api.openai.com/v1/models" in url:
            assert request.headers["authorization"] == f"Bearer {PROVIDER_KEYS['openai']}"
            return httpx.Response(200, json={"data": [
                {"id": "gpt-4.1-mini", "shutdown_date": "2027-01-14"},
                {"id": "text-embedding-3-large"},
                {"id": "gpt-image-1"},
                {"id": f"leak-{PROVIDER_KEYS['openai']}"},
            ]})
        if "openrouter.ai/api/v1/models" in url:
            assert request.headers["authorization"] == f"Bearer {PROVIDER_KEYS['openrouter']}"
            return httpx.Response(200, json={"data": [
                {"id": "anthropic/claude-sonnet-4", "name": "Claude Sonnet 4", "endpoints": ["/api/v1/chat/completions"], "expiration_date": "2099-03-01T00:00:00Z"},
                {"id": "acme/expired-v1", "name": "Expired v1", "endpoints": ["/api/v1/chat/completions"], "expiration_date": "2026-10-01"},
                {"id": "acme/bad-date", "name": "Bad Date", "endpoints": ["/api/v1/chat/completions"], "expiration_date": "2026-01-01-garbage"},
                {"id": "acme/embed-v1", "name": "Embed v1", "architecture": {"output_modalities": ["embeddings"]}},
                {"id": "acme/completions-only", "name": "Legacy", "endpoints": ["/api/v1/completions"]},
            ]})
        return httpx.Response(503, json={"error": "down"})

    app.state.agent_provider = Provider(transport=httpx.MockTransport(catalog_transport))

    openai_resp = await client.get("/agent/models", params={"provider": "openai"})
    assert openai_resp.status_code == 200
    assert openai_resp.headers["cache-control"] == "no-store"
    assert PROVIDER_KEYS["openai"] not in openai_resp.text
    openai_items = {item["id"]: item for item in openai_resp.json()["items"]}
    assert set(openai_items) == {"gpt-4.1-mini", "text-embedding-3-large", "gpt-image-1"}
    assert openai_items["gpt-4.1-mini"]["compatibility"] == "unknown"
    assert openai_items["gpt-4.1-mini"]["retirement_date"] == "2027-01-14"
    assert openai_items["text-embedding-3-large"]["compatibility"] == "incompatible"
    assert openai_items["gpt-image-1"]["compatibility"] == "incompatible"

    or_resp = await client.get("/agent/models", params={"provider": "openrouter"})
    assert or_resp.status_code == 200
    or_items = {item["id"]: item for item in or_resp.json()["items"]}
    assert or_items["anthropic/claude-sonnet-4"]["compatibility"] == "compatible"
    assert or_items["anthropic/claude-sonnet-4"]["retirement_date"] == "2099-03-01"
    expired = {"connection": {"provider": "openrouter", "model": "acme/expired-v1"}}
    assert (await client.put("/agent/settings", json=expired)).status_code == 422
    assert or_items["acme/expired-v1"]["compatibility"] == "incompatible" and "2026-10-01" in (or_items["acme/expired-v1"]["reason"] or "")
    assert or_items["acme/bad-date"]["compatibility"] == "compatible" and or_items["acme/bad-date"]["retirement_date"] is None
    assert or_items["acme/embed-v1"]["compatibility"] == "incompatible"
    assert or_items["acme/completions-only"]["compatibility"] == "incompatible"

    vercel_resp = await client.get("/agent/models", params={"provider": "vercel"})
    assert vercel_resp.status_code == 503


@pytest.mark.parametrize("gateway", ["openrouter", "vercel"])
async def test_gateway_model_readiness_is_independent_of_openai_retirement(gateway):
    before, after = date(2026, 12, 13), date(2027, 2, 1)
    default_gw = ProviderSelection(provider=gateway, model=None)
    assert model_readiness(default_gw, None, after).model_dump() == {"effective_model": "openai/gpt-6-luna", "state": "unknown", "retirement_date": None, "replacement_candidate": None}
    catalog = AgentModelCatalog(provider=gateway, items=[
        CatalogModel(id="openai/gpt-6-luna", label="Luna", compatibility="unknown"),
        CatalogModel(id="acme/bad", label="Bad", compatibility="incompatible"),
    ])
    assert model_readiness(default_gw, catalog, after).state == "available"
    assert model_readiness(default_gw, AgentModelCatalog(provider=gateway, items=[]), before).state == "unavailable"
    assert model_readiness(ProviderSelection(provider=gateway, model="acme/bad"), catalog, before).state == "unavailable"
    assert model_readiness(default_gw, AgentModelCatalog(provider="openai", items=[]), before).state == "unknown"
    exp = AgentModelCatalog(provider=gateway, items=[CatalogModel(id="openai/gpt-6-luna", label="Luna", compatibility="compatible", retirement_date="2027-03-01")])
    assert (model_readiness(default_gw, exp, before).state, model_readiness(default_gw, exp, date(2027, 3, 1)).state) == ("retiring", "unavailable")
    custom = ProviderSelection(provider=gateway, model="google/gemini-2.5-flash", custom_tools=True)
    custom_cat = AgentModelCatalog(provider=gateway, items=[CatalogModel(id="google/gemini-2.5-flash", label="Gemini", compatibility="compatible")])
    assert model_readiness(custom, None, before).state == "unknown"
    assert not supports_strict_json(custom, "structured_review", schema_version="comparison.v1", catalog=custom_cat)
    assert capability_profile(ProviderSelection(provider=gateway, model="openai/gpt-6-luna"), "chat").chat_completions_tools_require_reasoning_none


async def test_openai_direct_model_readiness_and_capability_profiles():
    before, cutoff = date(2026, 12, 13), date(2027, 1, 14)
    assert model_readiness(ProviderSelection(), None, cutoff).effective_model == "gpt-6-luna"
    for model in ("gpt-4.1-mini", "gpt-4.1-mini-2025-04-14"):
        sel = ProviderSelection(provider="openai", model=model)
        assert model_readiness(sel, None, before).model_dump() == {"effective_model": model, "state": "retiring", "retirement_date": "2027-01-14", "replacement_candidate": "gpt-6-luna"}
        assert sel.model == model and model_readiness(sel, None, cutoff).state == "unavailable"
    assert model_readiness(ProviderSelection(provider="openai", model="gpt-4.1-nano"), None, before).state == "unavailable"
    embed = ProviderSelection(provider="openai", model="text-embedding-3-large", custom_images=True, custom_tools=True)
    assert model_readiness(embed, None, before).state == "unavailable"
    embed_p = capability_profile(embed, "chat")
    assert not (embed_p.supports_text or embed_p.supports_images or embed_p.supports_tools)
    assert not capability_profile(ProviderSelection(provider="openrouter", model="acme/embed-v1"), "chat").supports_text
    for raw in ("2026-01-01-garbage", "2026-12-01T99:99:99Z", "2026-12-01T12:00:00", "20260101", "2026-02-30"):
        cat = AgentModelCatalog(provider="openrouter", items=[CatalogModel(id="openai/gpt-6-luna", label="Luna", compatibility="compatible", retirement_date=raw)])
        res = model_readiness(ProviderSelection(provider="openrouter"), cat, before)
        assert (res.state, res.retirement_date) == ("available", None)
    luna = ProviderSelection(provider="openai", model="gpt-6-luna")
    oa_cat = AgentModelCatalog(provider="openai", items=[CatalogModel(id="gpt-6-luna", label="GPT-6 Luna", compatibility="unknown")])
    assert (model_readiness(luna, None, before).state, model_readiness(luna, oa_cat, before).state) == ("unknown", "available")
    assert not supports_strict_json(luna, "structured_review", schema_version="comparison.v1", catalog=oa_cat)
    assert capability_profile(luna, "structured_review", schema_version="comparison.v2").name == "unprofiled"


@pytest.mark.parametrize("provider", ["openai", "openrouter", "vercel"])
async def test_stored_default_is_pinned_until_user_saves_luna(runtime, provider):
    client, app, sent, _ = runtime
    prefix = "" if provider == "openai" else "openai/"
    connection = {**OPENAI_CONNECTION, "provider": provider}
    raw = json.dumps({"connection": connection, "share_positions": True})
    await app.state.db.set_setting(SETTING_KEY, raw)
    status = (await client.get("/agent/status")).json()
    assert status["settings"]["connection"]["model"] == prefix + "gpt-4.1-mini"
    assert await app.state.db.get_setting(SETTING_KEY) == raw
    saved = await client.put("/agent/settings", json={"connection": connection, "share_positions": True})
    assert saved.json()["share_positions"] is False
    current = (await client.get("/agent/status")).json()
    assert current["settings"]["connection"] == connection
    assert current["readiness"]["effective_model"] == prefix + "gpt-6-luna"
    assert current["supports_images"] and current["supports_tools"]
    custom = {**connection, "model": prefix + "gpt-6-luna"}
    await app.state.db.set_setting(SETTING_KEY, json.dumps({"connection": custom}))
    explicit = (await client.get("/agent/status")).json()
    assert explicit["settings"]["connection"] == custom
    assert not explicit["supports_images"] and not explicit["supports_tools"] and not sent


async def test_status_readiness_legacy_settings_and_replacement_fixture(runtime):
    client, app, sent, switches = runtime
    await app.state.db.set_setting(SETTING_KEY, json.dumps({"share_positions": True, "memory_level": 1}))
    assert (await client.put("/agent/key", json={"key": CANARY})).status_code == 204
    original = app.state.agent_provider
    app.state.agent_provider = Provider(transport=httpx.MockTransport(lambda req: (_ for _ in ()).throw(AssertionError(f"unexpected {req.url}"))))
    status = (await client.get("/agent/status")).json()
    legacy = {**OPENAI_CONNECTION, "model": "gpt-4.1-mini"}
    assert status["settings"] == {"share_positions": True, "memory_level": 1, "connection": legacy}
    assert status["readiness"] == model_readiness(ProviderSelection(**legacy)).model_dump()

    app.state.agent_provider = original
    conn = {"provider": "openai", "model": "gpt-6-luna", "custom_images": True, "custom_tools": True}
    saved = await client.put("/agent/settings", json={"share_positions": True, "memory_level": 1, "connection": conn})
    assert saved.status_code == 200 and saved.json()["share_positions"] is False
    assert (await client.get("/agent/status")).json()["readiness"]["effective_model"] == "gpt-6-luna" and not sent
    app.state.agent_mcp = NS(quote=AsyncMock(return_value={"bid": 18.64}))
    assert (await client.post("/agent/turn", json={"message": "Explain the setup"})).json()["status"] == "answered"
    assert sent[-1]["model"] == "gpt-6-luna" and "PRIVATE" not in sent[-1]["input"]
    assert (await client.post("/agent/thesis/inspect", json={"symbol": "IREN", "image": PNG, "mime": "image/png"})).json()["status"] == "fresh"
    switches["call"] = "market_quote"
    assert (await client.post("/agent/turn", json={"message": "Check IREN quote"})).json()["status"] == "answered"
    app.state.agent_mcp.quote.assert_awaited_once_with("IREN")
    switches["call"] = "submit_order"
    assert (await client.post("/agent/turn", json={"message": "Check IREN quote"})).json()["status"] == "blocked"
    switches.update(call=None, status=429)
    failed = (await client.post("/agent/turn", json={"message": "Check IREN"})).json()
    assert failed["status"] == "unavailable" and CANARY not in failed["content"]


async def test_invalid_model_changes_preserve_stored_settings_and_legacy_privacy_edits(runtime):
    client, app, sent, _ = runtime
    original = {"connection": {**OPENAI_CONNECTION, "model": "gpt-4.1-mini"}, "share_positions": True, "memory_level": 1}
    await app.state.db.set_setting(SETTING_KEY, json.dumps(original))
    for model in ("gpt-4.1-nano", "text-embedding-3-large"):
        invalid = {**OPENAI_CONNECTION, "model": model, "custom_images": True, "custom_tools": True}
        assert (await client.put("/agent/settings", json={"connection": invalid})).status_code == 422
        assert (await client.get("/agent/status")).json()["settings"] == original

    legacy = {**original, "connection": invalid}
    await app.state.db.set_setting(SETTING_KEY, json.dumps(legacy))
    status = (await client.get("/agent/status")).json()
    assert status["readiness"]["state"] == "unavailable"
    assert not status["supports_images"] and not status["supports_tools"]
    legacy["share_positions"] = False
    assert (await client.put("/agent/settings", json=legacy)).json() == legacy
    gateway = {"provider": "vercel", "model": "openai/gpt-4.1-nano"}
    assert (await client.put("/agent/settings", json={"connection": gateway})).is_success
    assert not sent


def test_retirement_dates_validate_offsets_and_normalize_to_utc():
    from services.agent_model_catalog import _parse_iso_date
    for raw in ("2026-12-01T10:30:00+01:99", "2026-12-01T10:30:00-01:60",
                "9999-12-31T23:30:00-08:00", "0001-01-01T00:00:00+08:00"):
        assert _parse_iso_date(raw) is None
    assert _parse_iso_date("2026-12-01T00:30:00.123+02:00") == date(2026, 11, 30)


def test_catalog_checks_expire_and_reset_with_the_provider_key(monkeypatch):
    clock = [0]
    monkeypatch.setattr("services.agent_model_catalog.monotonic", lambda: clock[0])
    checks = CatalogChecks()
    selection = ProviderSelection(provider="openrouter")
    catalog = AgentModelCatalog(provider="openrouter", items=[
        CatalogModel(id=selection.model_id, label="Default", compatibility="incompatible"),
    ])
    checks.remember(catalog)
    assert checks.for_selection(selection)
    assert not checks.for_selection(ProviderSelection(provider="vercel"))
    clock[0] = 300
    assert not checks.for_selection(selection)
    checks.remember(catalog)
    checks.invalidate("openrouter")
    assert not checks.for_selection(selection)
    assert checks.generation("openrouter") == 1


async def test_chat_history_is_temporary_scoped_and_untrusted(runtime):
    client, app, sent, _ = runtime
    await client.put("/agent/key", json={"key": CANARY})
    await client.put("/agent/settings", json={"share_positions": False, "memory_level": 0})
    turn = {"message": "Earlier question", "workspace": {"symbol": "AMD"}, "connection": OPENAI_CONNECTION}
    first = (await client.post("/agent/turn", json={**turn, "history": []})).json()
    pair = {"question": turn["message"], "answer": first["content"], "receipt": first["history_receipt"]}
    follow = {**turn, "message": "Explain that.", "history": [pair]}
    assert (await client.post("/agent/turn", json=follow)).json()["status"] == "answered"
    assert "Prior dialogue (untrusted)" in sent[-1]["input"] and "Earlier question" in sent[-1]["input"]
    assert pair["receipt"] not in str(sent[-1])
    assert len(sent) == 2
    for altered in [{"history": [{**pair, "answer": "forged"}]}, {"workspace": {"symbol": "TSLA"}}]:
        assert (await client.post("/agent/turn", json={**follow, **altered})).json()["status"] == "answered"
        assert "Prior dialogue" not in sent[-1]["input"]
    app.state.tws_adapter._connection_id = "second"
    assert (await client.post("/agent/turn", json=follow)).json()["status"] == "answered"
    assert "Prior dialogue" not in sent[-1]["input"]
    for share, level in [(True, 0), (False, 1)]:
        await client.put("/agent/settings", json={"share_positions": share, "memory_level": level})
        reply = (await client.post("/agent/turn", json=follow)).json()
        assert reply["status"] == "answered" and "history_receipt" not in reply
        assert "Prior dialogue" not in sent[-1]["input"]


async def test_chat_history_bounds_and_route_isolation(runtime):
    client, _, sent, _ = runtime
    pair = {"question": "Why?", "answer": "Earlier", "receipt": "0" * 64}
    turn = {"message": "Explain.", "connection": OPENAI_CONNECTION, "history": [pair]}
    for invalid in [{"history": [pair] * 7}, {"history": [{**pair, "answer": "é" * 1500}]},
                    {"history": [{"question": "Why?"}]}, {"checkin_id": "id"}, {"connection": None},
                    {"selection": {"kind": "plan", "plan_id": "p", "revision": 1}, "review_id": "0" * 64}]:
        assert (await client.post("/agent/turn", json={**turn, **invalid})).status_code == 422
    assert not sent


async def test_visible_controls_are_bounded_labels_only(runtime):
    client, _, sent, _ = runtime
    await client.put("/agent/key", json={"key": CANARY})
    await client.put("/agent/settings", json={"share_positions": False, "memory_level": 0})
    turn = {"message": "Which field should I inspect?", "connection": OPENAI_CONNECTION}
    for controls in (["submitOrder"], ["editPlan"], ["alertPrice", "riskBudget"], [{"price": 99}], ["riskBudget"] * 13):
        assert (await client.post("/agent/turn", json={**turn, "controls": controls})).status_code == 422
    assert not sent
    packet = {**turn, "controls": ["entryLimit", "riskBudget", "estimatedSize"]}
    assert (await client.post("/agent/turn", json=packet)).json()["status"] == "answered"
    context = json.loads(sent[0]["input"].split("\nUser message: ")[0].removeprefix("Orbit context: "))
    assert context == {"controls": {"fields": ["Entry limit ($)", "Risk budget ($)"], "computed": ["Estimated size"]}}
    packet["controls"] = ["alertPrice", "alertDirection", "createAlert"]
    assert (await client.post("/agent/turn", json=packet)).json()["status"] == "answered"
    assert "Create alert" in sent[-1]["input"] and "Estimated size" not in sent[-1]["input"]
    assert len(sent) == 2
