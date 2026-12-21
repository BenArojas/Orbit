"""Focused Track 5 tests: Devil's Advocate & EOD Debrief privacy, memory gating, and read-only boundary."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from routers.agent_runtime import router as runtime_router
from services.agent_provider import Provider
from services.db import DatabaseService
from sidecar_security import SESSION_HEADER, SidecarSecurityMiddleware

SECRET = "track5-agent-secret"
HEADERS = {SESSION_HEADER: SECRET}
CANARY = "sk-track5-secret-canary"


class FakeKeyStore:
    def __init__(self, key: str | None = None):
        self.key = key

    async def status(self):
        return "configured" if self.key else "missing"

    async def load(self):
        return self.key


class FakeBroker:
    def is_connected(self):
        return True

    def connected_account_id(self):
        return "DU999999"

    def account_mode(self):
        return "paper"

    def get_reconciliation(self):
        return NS(positions=[
            NS(conid=101, symbol="NVDA", position=50, market_value=5000, account="DU999999", unrealized_pnl=100),
        ])


@pytest.fixture
async def coaching_app(tmp_path):
    db = DatabaseService(str(tmp_path / "coaching.db"))
    await db.initialize()
    await db.upsert_contract_metadata({"conid": 101, "symbol": "NVDA", "secType": "STK", "currency": "USD"})
    plan = await db.save_engine_plan({
        "conid": 101, "instrument": "stock", "direction": "long",
        "entry": "100", "stop": "98", "targets": ["106"], "risk_budget": "100", "playbook": "bo",
    })
    soon = (datetime.now(timezone.utc).date() + timedelta(days=2)).isoformat()
    await db.upsert_cached_catalyst(
        conid=101, symbol="NVDA", fetched_date=datetime.now(timezone.utc).date().isoformat(),
        earnings_date=soon, ex_dividend_date=None, earnings_status="available",
        dividend_status="unavailable", source="calendar_cache", payload={},
    )
    sent_bodies: list[dict] = []

    def handler(request):
        body = json.loads(request.content)
        sent_bodies.append(body)
        return httpx.Response(200, json={
            "status": "completed",
            "output": [{"type": "message", "content": [{"type": "output_text", "text": f"Critique OK {CANARY}"}]}],
        })

    app = FastAPI()
    app.add_middleware(SidecarSecurityMiddleware, secret=SECRET)
    app.include_router(runtime_router)
    app.state.db = db
    app.state.tws_adapter = FakeBroker()
    app.state.agent_keys = {"openai": FakeKeyStore(CANARY), "openrouter": FakeKeyStore(), "vercel": FakeKeyStore()}
    app.state.agent_provider = Provider(transport=httpx.MockTransport(handler))
    yield app, plan["id"], sent_bodies
    await db.close()


def test_devils_advocate_respects_share_positions_and_redacts_key(coaching_app):
    app, plan_id, sent = coaching_app
    client = TestClient(app)

    # Default share_positions=False: broker holdings MUST NOT be sent or checked
    res = client.post("/agent/critique", headers=HEADERS, json={"plan_id": plan_id})
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["status"] == "answered"
    assert data["shared_positions"] is False
    assert CANARY not in data["content"]
    assert "[redacted]" in data["content"]
    assert any(c["category"] == "earnings" for c in data["checks"])
    assert not any(c["category"] == "concentration" for c in data["checks"])
    assert "positions" not in sent[-1]["input"]
    assert "DU999999" not in sent[-1]["input"]

    # Opt in to share_positions=True: concentration check triggers and positions are allowlisted
    put_res = client.put("/agent/settings", headers=HEADERS, json={
        "share_positions": True, "memory_level": 0,
        "connection": {"provider": "openai", "model": None, "custom_images": False, "custom_tools": False},
    })
    assert put_res.status_code == 200

    res2 = client.post("/agent/critique", headers=HEADERS, json={"plan_id": plan_id})
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["shared_positions"] is True
    assert data2["used_memory"] is False
    assert any(c["category"] == "concentration" for c in data2["checks"])
    assert "review_memory" not in sent[-1]["input"]
    assert "DU999999" not in sent[-1]["input"]


def test_eod_debrief_local_and_ai_modes(coaching_app):
    app, _plan_id, sent = coaching_app
    client = TestClient(app)

    res = client.post("/agent/debrief", headers=HEADERS, json={"include_ai": False})
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "local_only"
    assert body["shared_positions"] is False
    assert body["metrics"]["overnight_holdings_shared"] is None

    res_ai = client.post("/agent/debrief", headers=HEADERS, json={"include_ai": True})
    assert res_ai.status_code == 200
    assert res_ai.json()["status"] == "answered"
    assert CANARY not in res_ai.json()["content"]
    assert len(sent) >= 1


def test_disconnected_debrief_does_not_call_provider(coaching_app):
    app, _, sent = coaching_app
    app.state.tws_adapter = None
    response = TestClient(app).post("/agent/debrief", headers=HEADERS, json={"include_ai": True})
    assert response.status_code == 200
    assert "Connect your broker account" in response.json()["content"]
    assert not response.json()["used_memory"] and not sent


@pytest.mark.parametrize("version", [1, 2])
def test_devils_advocate_strips_derived_checks_on_privacy_revocation(coaching_app, version):
    app, plan_id, sent = coaching_app
    client = TestClient(app)
    client.put("/agent/settings", headers=HEADERS, json={
        "share_positions": True, "memory_level": 1,
        "connection": {"provider": "openai", "model": None, "custom_images": False, "custom_tools": False},
    })
    # Revoke privacy right inside key.load() before outbound call
    orig_load = app.state.agent_keys["openai"].load

    async def revoke_on_load():
        await app.state.db.set_setting(
            "orbit.agent.privacy",
            json.dumps({
                "defaults_version": version,
                "share_positions": False, "memory_level": 0,
                "connection": {"provider": "openai", "model": None, "custom_images": False, "custom_tools": False},
            }),
        )
        return await orig_load()

    app.state.agent_keys["openai"].load = revoke_on_load
    res = client.post("/agent/critique", headers=HEADERS, json={"plan_id": plan_id})
    assert res.status_code == 200
    assert res.json()["shared_positions"] is False
    assert res.json()["used_memory"] is False
    if version == 1:
        assert res.json()["status"] == "unavailable"
        assert not sent
        return
    assert res.json()["status"] == "answered"
    outbound = sent[-1]["input"]
    assert "Already holding NVDA" not in outbound
    assert "positions" not in outbound
    assert "review_memory" not in outbound
