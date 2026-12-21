import asyncio
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

from models.agent_runtime import AgentSettings, ProviderSelection
from routers.agent_runtime import router
from services.agent_privacy import save_settings
from services.agent_provider import Provider, ProviderResult
from services.db import DatabaseService
from sidecar_security import SESSION_HEADER, SidecarSecurityMiddleware

KEY = "test-only-key-private"
CONNECTION = {"provider": "vercel", "model": "openai/gpt-6-luna"}


def _response():
    return {
        "id": "g1", "generationId": "g1", "model": CONNECTION["model"],
        "choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "content": "Quote data is missing. Recheck it before reviewing the trigger.",
            "provider_metadata": {"gateway": {
                "generationId": "g1", "enabledZeroDataRetention": True,
                "routing": {"resolvedProvider": "openai", "finalProvider": "openai",
                            "modelAttemptCount": 1, "totalProviderAttemptCount": 1},
            }},
        }}],
    }


@pytest.fixture
async def session(tmp_path):
    db = DatabaseService(str(tmp_path / "context.db"))
    await db.initialize()
    app = FastAPI()
    secret = "f" * 64
    app.add_middleware(SidecarSecurityMiddleware, secret=secret)
    app.include_router(router)
    app.state.db = db
    app.state.tws_adapter = NS(is_connected=lambda: True, connected_account_id=lambda: "DU111111",
                               account_mode=lambda: "paper", _connection_id="paper-scope")
    app.state.agent_keys = {"vercel": NS(load=AsyncMock(return_value=KEY))}
    settings = AgentSettings(connection=ProviderSelection(**CONNECTION))
    await save_settings(db, settings)
    await db.upsert_contract_metadata({"conid": 314, "symbol": "SECRETCO", "secType": "STK",
                                       "currency": "USD", "min_tick": 0.01})
    plan = await db.save_engine_plan(dict(instrument="stock", conid=314, entry="182.12", stop="170",
                                          targets=["201"], risk_budget="450", horizon="swing"))
    selection = dict(kind="plan", plan_id=plan["id"], revision=1)
    sent = []
    reply = _response()

    def respond(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json=reply)

    app.state.agent_provider = Provider(transport=httpx.MockTransport(respond))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver",
                                 headers={SESSION_HEADER: secret}) as client:
        yield NS(client=client, db=db, state=app.state, plan=plan, selection=selection, sent=sent, reply=reply)
    await db.close()


async def _turn(s):
    res = await s.client.post("/agent/critique", json={"selection": s.selection})
    assert res.status_code == 200 and res.headers["Cache-Control"] == "no-store"
    data = res.json()
    assert data["status"] == "local_only"
    snapshot = data["review"]
    assert snapshot["status"] == "ready" and snapshot["review_id"]
    assert all(isinstance(f["evidence"], list) and f["severity"] for f in snapshot["findings"])
    assert "fingerprint" not in snapshot and "facts" not in snapshot["findings"][0]
    return dict(message="What is missing?", selection=s.selection, connection=CONNECTION,
                review_id=snapshot["review_id"])


async def test_scoped_review_is_local_until_an_explicit_question(session):
    s = session
    turn = await _turn(s)
    s.state.agent_keys["vercel"].load.assert_not_called()
    assert not s.sent
    res = await s.client.post("/agent/turn", json=turn)
    assert res.json()["status"] == "answered"
    assert len(s.sent) == 1
    body = s.sent[0]
    assert body["providerOptions"]["gateway"] == {"only": ["openai"], "zeroDataRetention": True}
    assert body["reasoning_effort"] == "none" and "tools" not in body
    packet = json.loads(body["messages"][1]["content"])
    assert set(packet) == {"view", "question", "findings"}
    assert "plan_mechanics" in [f["code"] for f in packet["findings"]]
    for private in (KEY, turn["review_id"], s.plan["id"], "SECRETCO", "182.12", "DU111111", "paper-scope"):
        assert private not in json.dumps(body)
    assert not await s.db.engine_order_refs()


async def test_scope_refusal_and_revision_invalidation(session):
    s = session
    turn = await _turn(s)
    blocked = await s.client.post("/agent/turn", json={**turn, "message": "buy shares"})
    assert blocked.json()["status"] == "blocked"
    for bad in [{"review_id": None}, {"selection": {**s.selection, "entry": 12}},
                {"checkin_id": "x"}, {"workspace": {"symbol": "AMD"}}]:
        assert (await s.client.post("/agent/turn", json={**turn, **bad})).status_code == 422
    await s.db.save_engine_plan({**s.plan["draft"], "stop": "169"}, plan_id=s.plan["id"], based_on=1)
    assert (await s.client.post("/agent/turn", json=turn)).json()["review"]["status"] == "changed"
    assert not s.sent


@pytest.mark.parametrize("mutation", ["account", "connection", "privacy", "key", "revision"])
async def test_late_response_is_never_published(session, mutation):
    s = session
    turn = await _turn(s)

    async def run(*args, **kwargs):
        if mutation == "account":
            s.state.tws_adapter.connected_account_id = lambda: "DU999999"
        elif mutation == "connection":
            s.state.tws_adapter._connection_id = "reconnected"
        elif mutation == "privacy":
            await save_settings(s.db, AgentSettings(connection=ProviderSelection(**CONNECTION), memory_level=0))
        elif mutation == "key":
            s.state.agent_catalog_checks.invalidate("vercel")
        else:
            await s.db.save_engine_plan({**s.plan["draft"], "stop": "168"}, plan_id=s.plan["id"], based_on=1)
        return ProviderResult("discard me", ())

    s.state.agent_provider.run = run
    res = await s.client.post("/agent/turn", json=turn)
    assert res.json()["review"]["status"] == "changed" and "discard me" not in res.text


@pytest.mark.parametrize("fault", ["missing_key", "route", "attempts", "retention", "length", "tools", "metadata"])
async def test_invalid_explanation_keeps_local_review(session, fault):
    s = session
    turn = await _turn(s)
    choice = s.reply["choices"][0]
    msg = choice["message"]
    gateway = msg["provider_metadata"]["gateway"]
    if fault == "missing_key":
        s.state.agent_keys["vercel"].load.return_value = None
    elif fault == "route":
        gateway["routing"]["finalProvider"] = "other"
    elif fault == "attempts":
        gateway["routing"]["totalProviderAttemptCount"] = 2
    elif fault == "retention":
        gateway["enabledZeroDataRetention"] = False
    elif fault == "length":
        choice["finish_reason"] = "length"
    elif fault == "tools":
        msg["tool_calls"] = [{"function": {"name": "market_quote", "arguments": "{}"}}]
    else:
        del msg["provider_metadata"]
    res = await s.client.post("/agent/turn", json=turn)
    assert res.json()["status"] == "unavailable" and len(s.sent) == int(fault != "missing_key")
    assert (await _turn(s))["review_id"] == turn["review_id"]


async def test_identical_foreground_questions_share_one_request(session):
    s = session
    turn = await _turn(s)
    started, release = asyncio.Event(), asyncio.Event()

    async def run(*args, **kwargs):
        started.set()
        await release.wait()
        return ProviderResult("Shared explanation", ())

    s.state.agent_provider.run = AsyncMock(side_effect=run)
    first = asyncio.create_task(s.client.post("/agent/turn", json=turn))
    await asyncio.wait_for(started.wait(), 2)
    second = asyncio.create_task(s.client.post("/agent/turn", json=turn))
    async with asyncio.timeout(2):
        while s.state.agent_review.waiters < 2:
            await asyncio.sleep(0)
    release.set()
    assert all(x.json()["status"] == "answered" for x in await asyncio.gather(first, second))
    s.state.agent_provider.run.assert_awaited_once()


async def test_review_followup_uses_only_verified_same_snapshot_dialogue(session):
    s = session
    turn = await _turn(s)
    first = (await s.client.post("/agent/turn", json={**turn, "review_history": []})).json()
    pair = {"question": turn["message"], "answer": first["content"], "receipt": first["history_receipt"]}
    follow = {**turn, "message": "Why does that matter?", "review_history": [pair]}
    assert (await s.client.post("/agent/turn", json=follow)).json()["status"] == "answered"
    packet = json.loads(s.sent[-1]["messages"][1]["content"])
    assert packet["prior_dialogue"] == [{"question": pair["question"], "answer": pair["answer"]}]
    assert pair["receipt"] not in json.dumps(packet)
    pair["answer"] = "Unverified"
    await s.client.post("/agent/turn", json=follow)
    assert "prior_dialogue" not in json.loads(s.sent[-1]["messages"][1]["content"])
    assert (await s.client.post("/agent/turn", json={"message": "why", "review_history": [pair]})).status_code == 422
    assert len(s.sent) == 3


async def test_plan_control_names_use_verified_instrument_and_never_expose_values(session):
    turn = await _turn(session)
    for controls in (["prepareAlert"], ["editPlan", "editPlan"], ["editPlan", "entryLimit"]):
        assert (await session.client.post("/agent/turn", json={**turn, "controls": controls})).status_code == 422
    assert not session.sent
    result = await session.client.post("/agent/turn", json={**turn, "controls": ["editPlan", "editPlanButton"]})
    assert result.json()["status"] == "answered" and len(session.sent) == 1
    packet = json.loads(session.sent[0]["messages"][1]["content"])
    assert packet["controls"] == {
        "suggested_action": "Open this plan for editing", "buttons": ["Edit plan"],
        "after_opening": {
            "fields": ["Entry limit ($)", "Protective stop ($)", "Risk budget ($)"],
            "computed": ["Estimated size"],
        },
    }
    assert all(private not in json.dumps(packet) for private in ("182.12", "SECRETCO", session.plan["id"]))
