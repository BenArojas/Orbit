"""Part 1 Co-Pilot engine, stability & clarity backend tests."""
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import httpx
import pytest

from benchmarks.agent_phase2d_fixtures import CASES, build_market
from models.agent_review import SetupSelection
from models.agent_runtime import AgentTurn, ProviderSelection
from services.agent_model_catalog import CatalogChecks
from services.agent_provider import Provider
from services.agent_review_context import ForegroundReview, local_review
from services.agent_setup_review import resolve_setup
from services.plan_engine import PlanEngine
from tests.test_agent_runtime import CANARY, OPENAI_CONNECTION, runtime  # noqa: F401

CASES_BY_NAME = {c.name: c for c in CASES}


@pytest.mark.asyncio
async def test_single_setup_survives_board_rotation_sector_expiry_and_includes_draft_proposal():
    market = build_market(CASES_BY_NAME["decisive_sector"], "openai", "gpt-6-luna")
    base_sel = market.request.selection.model_dump(mode="json")
    # Advance 25s (> 20s BOARD_TTL_SEC, < 60s fixture row TTL) and pass an expired sector_ref + stale snapshot_id.
    market.clock.elapsed = 25
    sel = SetupSelection.model_validate({
        **base_sel, "kind": "setup", "conid": 101, "timeframe": "1d",
        "source": "all", "snapshot_id": "stale-board-1", "sector_ref": "sr_expired_fixture_0000000000", "peer_refs": [],
    })
    snap = await resolve_setup(sel, adapter=market.adapter, db=market.db, rs=market.rs, assessment=market.assessment)
    assert snap.status == "ready"
    assert snap.draft_proposal is not None and snap.draft_proposal.conid == 101
    # Broker-only source must still fail closed when board rotated/expired.
    broker_sel = sel.model_copy(update={"source": "broker"})
    failed = await resolve_setup(broker_sel, adapter=market.adapter, db=market.db, rs=market.rs, assessment=market.assessment)
    assert failed.status == "unavailable"


@pytest.mark.asyncio
async def test_structural_review_id_survives_5s_quote_tick_but_rejects_settings_epoch_change():
    market = build_market(CASES_BY_NAME["decisive_sector"], "openai", "gpt-6-luna")
    observed_at = market.now_utc()
    market.adapter._quote_pool = NS(
        get_warm_with_meta=lambda conid, *, max_age_sec: (NS(last=105.0, market_data_type="live"), observed_at, False),
    )
    sel = SetupSelection.model_validate({
        **market.request.selection.model_dump(mode="json"),
        "kind": "setup", "conid": 101, "timeframe": "1d", "peer_refs": [],
    })
    state = NS(
        tws_adapter=market.adapter, rs_leaders=market.rs, market_assessment=market.assessment,
        agent_keys={"openai": NS(load=AsyncMock(return_value=CANARY))},
        agent_provider=Provider(transport=httpx.MockTransport(lambda req: httpx.Response(200, json={
            "status": "completed",
            "output": [{"type": "message", "content": [{"type": "output_text", "text": "Leader setup passes rules."}]}],
        }))),
        agent_review_epoch=0,
    )
    checks = CatalogChecks()
    critique = await local_review(sel, state=state, db=market.db, checks=checks)
    assert critique.review is not None and critique.review.review_id is not None
    old_review_id = critique.review.review_id

    # Advance 6s past the 5s quote TTL (within 90s structural grace window).
    market.clock.elapsed = 6
    fg = ForegroundReview()
    turn = AgentTurn(message="What stands out?", selection=sel, review_id=old_review_id, connection=ProviderSelection(provider="openai", model="gpt-6-luna"))
    reply = await fg.explain(turn, state=state, db=market.db, checks=checks)
    assert reply.status == "answered" and "passes rules" in reply.content

    # Bumping agent_review_epoch (privacy/settings mutation) immediately invalidates structural HMAC.
    state.agent_review_epoch = 1
    stale_reply = await fg.explain(turn, state=state, db=market.db, checks=checks)
    assert stale_reply.status == "unavailable"


@pytest.mark.asyncio
async def test_streaming_turn_and_expanded_readonly_tools(runtime):  # noqa: F811
    client, app, sent, _ = runtime
    await client.put("/agent/key", json={"key": CANARY})
    calls_made = []

    async def fake_call(name, args):
        calls_made.append((name, args))
        return {"symbol": args["symbol"], "sma_50": 20.76, "rs_percentile": 86}

    app.state.agent_mcp = NS(call=fake_call)
    step = [0]

    def sse_upstream(request):
        body = json.loads(request.content)
        sent.append(body)
        step[0] += 1
        if step[0] == 1:
            names = [t["name"] for t in body["tools"]]
            assert names == [
                "market_quote",
                "ticker_technicals",
                "playbook_evaluation",
                "themes_board",
                "theme_detail",
                "theme_holds",
                "search_trading_memory",
                "analyze_review_sql",
                "run_specialist_investigation",
                "propose_price_alert",
                "propose_plan_draft",
                "start_thesis_builder",
            ]
            sse = (
                'data: {"type":"response.output_item.done","item":{"type":"function_call","name":"ticker_technicals","arguments":"{\\"symbol\\":\\"PRCH\\"}"}}\n\n'
                'data: {"type":"response.completed"}\n\n'
            )
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse.encode())
        assert "tools" not in body
        sse = (
            'data: {"type":"response.output_text.delta","delta":"PRCH sits above "}\n\n'
            f'data: {{"type":"response.output_text.delta","delta":"its 50-day SMA ({CANARY})."}}\n\n'
            'data: {"type":"response.completed"}\n\n'
        )
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse.encode())

    app.state.agent_provider = Provider(transport=httpx.MockTransport(sse_upstream))
    resp = await client.post("/agent/turn/stream", json={
        "message": "How are PRCH technicals?", "connection": OPENAI_CONNECTION, "workspace": {"symbol": "PRCH"},
    })
    assert resp.status_code == 200
    chunks = [json.loads(line) for line in resp.text.strip().splitlines()]
    deltas = [c["delta"] for c in chunks if c["type"] == "delta"]
    done = next(c for c in chunks if c["type"] == "done")
    assert calls_made == [("ticker_technicals", {"symbol": "PRCH"})]
    assert "".join(deltas) == "PRCH sits above its 50-day SMA ([redacted])."
    assert done["reply"]["status"] == "answered" and CANARY not in resp.text


@pytest.mark.asyncio
async def test_blocked_order_stream_and_memory_level_2_status(runtime):  # noqa: F811
    client, _, _, _ = runtime
    blocked = await client.post("/agent/turn/stream", json={"message": "Buy 100 shares of PRCH now"})
    lines = [json.loads(line) for line in blocked.text.strip().splitlines()]
    assert len(lines) == 1 and lines[0]["reply"]["status"] == "blocked"

    saved = await client.put("/agent/settings", json={"share_positions": False, "memory_level": 2})
    assert saved.status_code == 200 and saved.json()["memory_level"] == 2
    status = (await client.get("/agent/status")).json()
    assert "behavioral_memory" in status
    assert status["behavioral_memory"]["session_guardrails"]["closed_today"] == 0


@pytest.mark.asyncio
async def test_thesis_parse_setup_draft_and_pre_market_brief_routes(runtime, monkeypatch):  # noqa: F811
    client, app, _, _ = runtime
    init = PlanEngine.__init__
    monkeypatch.setattr(PlanEngine, "__init__", lambda self, db, adapter, **kw: init(self, db, adapter, now=lambda: adapter.now))

    soon = (datetime.now(timezone.utc).date() + timedelta(days=2)).isoformat()
    await app.state.db.upsert_cached_conid("IREN", "STK", 1)
    await app.state.db.upsert_cached_catalyst(
        conid=1, symbol="IREN", earnings_date=soon, ex_dividend_date=None,
        earnings_status="upcoming", dividend_status="none", source="ibkr", fetched_date=soon, payload={},
    )
    parsed = await client.post("/agent/thesis/parse", json={
        "notes": "Swing $IREN breakout over 18.85, invalidation below 18.05, risk $200",
    })
    assert parsed.status_code == 200
    p_body = parsed.json()
    assert p_body["symbol"] == "IREN" and p_body["horizon"] == "swing" and p_body["risk_budget"] == "200"
    assert any("reports earnings" in w for w in p_body["warnings"])

    draft_resp = await client.post("/agent/thesis/setup-draft", json={"conid": 1, "playbook_id": "bo", "risk_budget": "150"})
    assert draft_resp.status_code == 200
    d_body = draft_resp.json()
    assert d_body["symbol"] == "IREN" and d_body["sizing"]["quantity"] >= 1
    assert await app.state.db.engine_plans() == []

    brief_resp = await client.post("/agent/brief", json={"phase": "pre_market", "include_ai": False})
    assert brief_resp.status_code == 200
    b_body = brief_resp.json()
    assert b_body["phase"] == "pre_market" and b_body["status"] == "local_only"
    assert b_body["pre_market"]["watching_plans"] == 0
