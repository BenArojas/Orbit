"""End-to-end LangGraph tests for Feature #3 Conversational Thesis-to-Plan Builder."""
import json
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
async def test_conversational_thesis_needs_input_then_select_subset_across_wal_restart(runtime, tmp_path, monkeypatch):  # noqa: F811
    client, app, _, _ = runtime
    await client.put("/agent/key", json={"key": CANARY})
    init = PlanEngine.__init__
    monkeypatch.setattr(PlanEngine, "__init__", lambda self, db, adapter, **kw: init(self, db, adapter, now=lambda: adapter.now))
    await app.state.db.upsert_cached_conid("IREN", "STK", 1)

    ckpt_path = str(tmp_path / "thesis_checkpoints.db")
    store = AgentCheckpointStore(ckpt_path)
    await store.open()
    app.state.agent_checkpoints = store

    def upstream(request):
        body = json.loads(request.content)
        if "Trader thesis notes:" in str(body.get("input", "")):
            return httpx.Response(200, json={
                "status": "completed",
                "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps({
                    "symbol": "IREN", "horizon": "swing", "risk_budget": None,
                    "entry_idea": "Pullback to 50d SMA", "invalidation_idea": "Below 18.00", "warnings": [],
                })}]}],
            })
        sse = (
            'data: {"type":"response.output_item.done","item":{"type":"function_call","name":"start_thesis_builder",'
            '"arguments":"{\\"notes\\":\\"Looking at swinging IREN off the 50d SMA\\",\\"symbol\\":\\"IREN\\",\\"horizon\\":\\"swing\\",\\"risk_budget\\":null}"}}\n\n'
            'data: {"type":"response.completed"}\n\n'
        )
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse.encode())

    app.state.agent_provider = Provider(transport=httpx.MockTransport(upstream))
    try:
        # Stage 1: Missing risk_budget pauses in needs_input.
        resp1 = await client.post("/agent/turn/stream", json={
            "message": "Help me build a plan for swinging IREN off the 50d SMA",
            "connection": OPENAI_CONNECTION,
            "workspace": {"symbol": "IREN"},
        })
        chunks1 = _parse_ndjson(resp1.text)
        card1 = next(c["card"] for c in chunks1 if c["type"] == "card")
        assert card1["kind"] == "thesis_builder" and card1["state"] == "needs_input"
        assert card1["symbol"] == "IREN" and card1["entry_idea"] == "Pullback to 50d SMA"
        assert await app.state.db.engine_plans() == []

        # Reopen WAL checkpointer to verify persistence.
        await store.close()
        reopened = AgentCheckpointStore(ckpt_path)
        await reopened.open()
        app.state.agent_checkpoints = reopened

        # Over max_risk guardrail keeps card editable in needs_input with error_message.
        bad_risk = await client.post("/agent/turn/resume", json={
            "thread_id": card1["thread_id"],
            "interrupt_id": card1["interrupt_id"],
            "decision": "confirm",
            "graph_kind": "thesis",
            "thesis_edits": {"action": "submit_inputs", "symbol": "IREN", "horizon": "swing", "risk_budget": "999999"},
        })
        retry_card = next(c["card"] for c in _parse_ndjson(bad_risk.text) if c["type"] == "card")
        assert retry_card["state"] == "needs_input" and retry_card["error_message"]
        assert retry_card["interrupt_id"] != card1["interrupt_id"]

        # Valid risk budget transitions to Stage 2 (select_alternatives).
        resp2 = await client.post("/agent/turn/resume", json={
            "thread_id": retry_card["thread_id"],
            "interrupt_id": retry_card["interrupt_id"],
            "decision": "confirm",
            "graph_kind": "thesis",
            "thesis_edits": {"action": "submit_inputs", "symbol": "IREN", "horizon": "swing", "risk_budget": "200"},
        })
        card2 = next(c["card"] for c in _parse_ndjson(resp2.text) if c["type"] == "card")
        assert card2["state"] == "select_alternatives"
        available = [a["name"] for a in card2["alternatives"] if a["available"]]
        assert len(available) >= 1
        assert await app.state.db.engine_plans() == []

        # Stage 3: User selects ONLY the first available alternative and confirms.
        chosen = [available[0]]
        resp3 = await client.post("/agent/turn/resume", json={
            "thread_id": card2["thread_id"],
            "interrupt_id": card2["interrupt_id"],
            "decision": "confirm",
            "graph_kind": "thesis",
            "thesis_edits": {"action": "confirm_selection", "selected_alternatives": chosen},
        })
        card3 = next(c["card"] for c in _parse_ndjson(resp3.text) if c["type"] == "card")
        assert card3["state"] == "confirmed"
        assert card3["saved_names"] == chosen and len(card3["saved_plan_ids"]) == 1
        plans = await app.state.db.engine_plans()
        assert len(plans) == 1

        # Replay of old interrupt_id must NOT save duplicate plans.
        replay = await client.post("/agent/turn/resume", json={
            "thread_id": card2["thread_id"],
            "interrupt_id": card2["interrupt_id"],
            "decision": "confirm",
            "graph_kind": "thesis",
            "thesis_edits": {"action": "confirm_selection", "selected_alternatives": chosen},
        })
        assert _parse_ndjson(replay.text)[-1]["reply"]["status"] == "unavailable"
        assert len(await app.state.db.engine_plans()) == 1
    finally:
        await app.state.agent_checkpoints.close()


@pytest.mark.asyncio
async def test_complete_thesis_skips_input_stage_supports_revise_and_cancel(runtime, monkeypatch):  # noqa: F811
    client, app, _, _ = runtime
    await client.put("/agent/key", json={"key": CANARY})
    init = PlanEngine.__init__
    monkeypatch.setattr(PlanEngine, "__init__", lambda self, db, adapter, **kw: init(self, db, adapter, now=lambda: adapter.now))
    await app.state.db.upsert_cached_conid("IREN", "STK", 1)

    def upstream(request):
        body = json.loads(request.content)
        if "Trader thesis notes:" in str(body.get("input", "")):
            return httpx.Response(200, json={
                "status": "completed",
                "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps({
                    "symbol": "IREN", "horizon": "swing", "risk_budget": "200",
                    "entry_idea": None, "invalidation_idea": None, "warnings": [],
                })}]}],
            })
        sse = (
            'data: {"type":"response.output_item.done","item":{"type":"function_call","name":"start_thesis_builder",'
            '"arguments":"{\\"notes\\":\\"Swing IREN risk $200\\",\\"symbol\\":\\"IREN\\",\\"horizon\\":\\"swing\\",\\"risk_budget\\":200}"}}\n\n'
            'data: {"type":"response.completed"}\n\n'
        )
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse.encode())

    app.state.agent_provider = Provider(transport=httpx.MockTransport(upstream))
    try:
        # Complete thesis jumps directly to select_alternatives.
        resp = await client.post("/agent/turn/stream", json={
            "message": "Swing IREN risk $200",
            "connection": OPENAI_CONNECTION,
            "workspace": {"symbol": "IREN"},
        })
        card = next(c["card"] for c in _parse_ndjson(resp.text) if c["type"] == "card")
        assert card["state"] == "select_alternatives"

        # User clicks "Change inputs" -> returns to needs_input and clears stale alternatives.
        revise = await client.post("/agent/turn/resume", json={
            "thread_id": card["thread_id"],
            "interrupt_id": card["interrupt_id"],
            "decision": "confirm",
            "graph_kind": "thesis",
            "thesis_edits": {"action": "revise_inputs"},
        })
        revised = next(c["card"] for c in _parse_ndjson(revise.text) if c["type"] == "card")
        assert revised["state"] == "needs_input" and revised["interrupt_id"] != card["interrupt_id"]
        assert revised["alternatives"] == [] and revised.get("market") is None

        # Cancel writes nothing to DB.
        cancelled = await client.post("/agent/turn/resume", json={
            "thread_id": revised["thread_id"],
            "interrupt_id": revised["interrupt_id"],
            "decision": "cancel",
            "graph_kind": "thesis",
        })
        cancel_card = next(c["card"] for c in _parse_ndjson(cancelled.text) if c["type"] == "card")
        assert cancel_card["state"] == "cancelled"
        assert await app.state.db.engine_plans() == []
    finally:
        store = getattr(app.state, "agent_checkpoints", None)
        if store is not None:
            await store.close()


@pytest.mark.asyncio
async def test_order_action_blocked_before_thesis_builder(runtime):  # noqa: F811
    client, app, _, _ = runtime
    await client.put("/agent/key", json={"key": CANARY})
    app.state.agent_provider = Provider(transport=httpx.MockTransport(AsyncMock()))
    resp = await client.post("/agent/turn/stream", json={
        "message": "Buy 5 IREN call contracts right now",
        "connection": OPENAI_CONNECTION,
    })
    chunks = _parse_ndjson(resp.text)
    assert len(chunks) == 1 and chunks[0]["reply"]["status"] == "blocked"
