"""End-to-end LangGraph HITL pause-and-confirm tests for alerts and plan drafts."""
import json
import os
from unittest.mock import AsyncMock

import httpx
import pytest

from services.agent_checkpoint_store import AgentCheckpointStore
from services.agent_provider import Provider
from services.plan_engine import PlanEngine
from tests.test_agent_runtime import CANARY, OPENAI_CONNECTION, runtime  # noqa: F811


def _parse_ndjson(text: str) -> list[dict]:
    return [json.loads(line) for line in text.strip().splitlines() if line.strip()]


@pytest.mark.asyncio
async def test_hitl_price_alert_pause_edit_confirm_and_replay_protection(runtime, tmp_path):  # noqa: F811
    client, app, _, _ = runtime
    await client.put("/agent/key", json={"key": CANARY})
    await app.state.db.upsert_cached_conid("IREN", "STK", 1)

    ckpt_path = str(tmp_path / "agent_checkpoints.db")
    store = AgentCheckpointStore(ckpt_path)
    await store.open()
    app.state.agent_checkpoints = store

    def sse_propose_alert(_request):
        sse = (
            'data: {"type":"response.output_item.done","item":{"type":"function_call","name":"propose_price_alert",'
            '"arguments":"{\\"symbol\\":\\"IREN\\",\\"price\\":19.25,\\"direction\\":\\"crosses_above\\",\\"note\\":\\"IREN breakout\\"}"}}\n\n'
            'data: {"type":"response.completed"}\n\n'
        )
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse.encode())

    app.state.agent_provider = Provider(transport=httpx.MockTransport(sse_propose_alert))
    try:
        assert os.environ.get("LANGSMITH_TRACING") == "false"
        resp = await client.post("/agent/turn/stream", json={
            "message": "Alert me if IREN crosses above 19.25",
            "connection": OPENAI_CONNECTION,
            "workspace": {"symbol": "IREN"},
        })
        assert resp.status_code == 200
        chunks = _parse_ndjson(resp.text)
        card_chunk = next(c for c in chunks if c["type"] == "card")
        done_chunk = next(c for c in chunks if c["type"] == "done")
        card = card_chunk["card"]
        assert card["kind"] == "hitl_alert" and card["state"] == "pending_confirm"
        assert card["symbol"] == "IREN" and card["conid"] == 1 and card["price"] == 19.25
        assert done_chunk["reply"]["status"] == "awaiting_confirmation"
        # Nothing written to trigger_rules before explicit human confirmation.
        assert await app.state.db.get_trigger_rules(enabled_only=False) == []

        # Re-open checkpoint DB from disk to prove SQLite WAL persistence across restarts.
        await store.close()
        reopened = AgentCheckpointStore(ckpt_path)
        await reopened.open()
        app.state.agent_checkpoints = reopened

        resume_resp = await client.post("/agent/turn/resume", json={
            "thread_id": card["thread_id"],
            "interrupt_id": card["interrupt_id"],
            "decision": "confirm",
            "alert_edits": {"price": 19.5, "name": "IREN revised alert"},
        })
        assert resume_resp.status_code == 200
        resumed = _parse_ndjson(resume_resp.text)
        confirmed_card = next(c["card"] for c in resumed if c["type"] == "card")
        assert confirmed_card["id"] == card["id"]
        assert confirmed_card["state"] == "confirmed"
        assert confirmed_card["price"] == 19.5
        assert confirmed_card["saved_rule_id"] is not None

        rules = await app.state.db.get_trigger_rules(enabled_only=False)
        assert len(rules) == 1
        assert rules[0]["name"] == "IREN revised alert"
        assert rules[0]["conditions"][0]["threshold"] == 19.5

        # Replaying the already-completed interrupt must NOT create a duplicate rule.
        replay = await client.post("/agent/turn/resume", json={
            "thread_id": card["thread_id"],
            "interrupt_id": card["interrupt_id"],
            "decision": "confirm",
        })
        replay_done = _parse_ndjson(replay.text)[-1]
        assert replay_done["reply"]["status"] == "unavailable"
        assert len(await app.state.db.get_trigger_rules(enabled_only=False)) == 1
    finally:
        await app.state.agent_checkpoints.close()


@pytest.mark.asyncio
async def test_hitl_plan_draft_guardrail_retry_confirm_and_cancel(runtime, monkeypatch):  # noqa: F811
    client, app, _, _ = runtime
    await client.put("/agent/key", json={"key": CANARY})
    init = PlanEngine.__init__
    monkeypatch.setattr(PlanEngine, "__init__", lambda self, db, adapter, **kw: init(self, db, adapter, now=lambda: adapter.now))
    await app.state.db.upsert_cached_conid("IREN", "STK", 1)

    def sse_propose_draft(_request):
        sse = (
            'data: {"type":"response.output_item.done","item":{"type":"function_call","name":"propose_plan_draft",'
            '"arguments":"{\\"symbol\\":\\"IREN\\",\\"horizon\\":\\"swing\\",\\"risk_budget\\":150,\\"playbook_id\\":\\"bo\\"}"}}\n\n'
            'data: {"type":"response.completed"}\n\n'
        )
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse.encode())

    app.state.agent_provider = Provider(transport=httpx.MockTransport(sse_propose_draft))
    try:
        resp = await client.post("/agent/turn/stream", json={
            "message": "Draft a swing plan for IREN risking $150",
            "connection": OPENAI_CONNECTION,
            "workspace": {"symbol": "IREN"},
        })
        chunks = _parse_ndjson(resp.text)
        card = next(c["card"] for c in chunks if c["type"] == "card")
        assert card["kind"] == "hitl_draft" and card["state"] == "pending_confirm"
        assert card["quantity"] >= 1
        assert await app.state.db.engine_plans() == []

        # Invalid edit (stop >= entry) keeps card pending with an error and fresh interrupt_id.
        bad_resume = await client.post("/agent/turn/resume", json={
            "thread_id": card["thread_id"],
            "interrupt_id": card["interrupt_id"],
            "decision": "confirm",
            "draft_edits": {"stop": card["entry"]},
        })
        bad_chunks = _parse_ndjson(bad_resume.text)
        retry_card = next(c["card"] for c in bad_chunks if c["type"] == "card")
        assert retry_card["state"] == "pending_confirm"
        assert retry_card["error_message"] and retry_card["interrupt_id"] != card["interrupt_id"]
        assert await app.state.db.engine_plans() == []

        # Valid confirm saves a local draft only (zero IBKR orders).
        ok_resume = await client.post("/agent/turn/resume", json={
            "thread_id": retry_card["thread_id"],
            "interrupt_id": retry_card["interrupt_id"],
            "decision": "confirm",
            "draft_edits": {"risk_budget": "120"},
        })
        ok_chunks = _parse_ndjson(ok_resume.text)
        saved_card = next(c["card"] for c in ok_chunks if c["type"] == "card")
        assert saved_card["state"] == "confirmed" and saved_card["saved_plan_id"]
        assert saved_card["risk_budget"] == "120"
        plans = await app.state.db.engine_plans()
        assert len(plans) == 1

        # Cancel flow writes nothing to DB.
        resp2 = await client.post("/agent/turn/stream", json={
            "message": "Draft another IREN plan",
            "connection": OPENAI_CONNECTION,
            "workspace": {"symbol": "IREN"},
        })
        card2 = next(c["card"] for c in _parse_ndjson(resp2.text) if c["type"] == "card")
        cancel_resp = await client.post("/agent/turn/resume", json={
            "thread_id": card2["thread_id"],
            "interrupt_id": card2["interrupt_id"],
            "decision": "cancel",
        })
        cancelled_card = next(c["card"] for c in _parse_ndjson(cancel_resp.text) if c["type"] == "card")
        assert cancelled_card["state"] == "cancelled"
        assert len(await app.state.db.engine_plans()) == 1
    finally:
        store = getattr(app.state, "agent_checkpoints", None)
        if store is not None:
            await store.close()


@pytest.mark.asyncio
async def test_order_action_still_blocked_before_hitl_graph(runtime):  # noqa: F811
    client, app, _, _ = runtime
    await client.put("/agent/key", json={"key": CANARY})
    app.state.agent_provider = Provider(transport=httpx.MockTransport(AsyncMock()))
    resp = await client.post("/agent/turn/stream", json={
        "message": "Buy 100 shares of IREN at market now",
        "connection": OPENAI_CONNECTION,
    })
    chunks = _parse_ndjson(resp.text)
    assert len(chunks) == 1 and chunks[0]["reply"]["status"] == "blocked"
