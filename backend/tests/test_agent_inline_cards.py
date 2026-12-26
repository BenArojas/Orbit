"""Tests for Feature #1 dynamic inline card projections and NDJSON streaming."""
import json
import math
from types import SimpleNamespace as NS

import httpx
import pytest

from domain.agent_inline_cards import build_inline_card, build_tool_progress, parse_tool_symbol
from services.agent_provider import Provider
from tests.test_agent_runtime import CANARY, OPENAI_CONNECTION, runtime  # noqa: F401


def test_parse_tool_symbol_and_progress_copy():
    assert parse_tool_symbol('{"symbol":"nvda"}') == "NVDA"
    assert parse_tool_symbol('{"symbol":"BRK.B"}') == "BRK.B"
    assert parse_tool_symbol('{"symbol":"bad ticker!"}') == "UNKNOWN"
    assert parse_tool_symbol("not-json") == "UNKNOWN"

    running = build_tool_progress(0, "market_quote", "NVDA", "running")
    done = build_tool_progress(0, "market_quote", "NVDA", "done")
    unknown = build_tool_progress(1, "playbook_evaluation", "UNKNOWN", "running")
    assert running is not None and running.id == "tool-0-market_quote-NVDA"
    assert running.label == "Fetching NVDA quote…"
    assert done is not None and done.label == "Fetched NVDA quote"
    assert unknown is not None and unknown.label == "Checking playbooks…"
    assert build_tool_progress(0, "unknown_tool", "NVDA", "running") is None


def test_build_inline_cards_cover_quote_technicals_playbooks_and_unavailable():
    quote = build_inline_card(0, "market_quote", "NVDA", {
        "symbol": "NVDA", "status": "available", "bid": 135.1, "ask": 135.2,
        "market_data_type": "live", "entry_data_eligible": True, "freshness": "fresh",
    })
    assert quote is not None and quote.kind == "market_quote"
    assert quote.id == "card-0-market_quote-NVDA" and quote.bid == 135.1 and quote.entry_data_eligible is True

    frozen = build_inline_card(0, "market_quote", "NVDA", {
        "symbol": "NVDA", "status": "unavailable", "market_data_type": "frozen",
    })
    assert frozen is not None and frozen.status == "unavailable" and frozen.bid is None

    tech = build_inline_card(1, "ticker_technicals", "PRCH", {
        "symbol": "PRCH", "last_close": 21.4, "sma_50": 20.76, "sma_200": math.nan,
        "rs_percentile": 86, "earnings_days": 3,
    })
    assert tech is not None and tech.kind == "ticker_technicals"
    assert tech.status == "available" and tech.sma_50 == 20.76 and tech.sma_200 is None and tech.earnings_days == 3

    pb = build_inline_card(2, "playbook_evaluation", "PRCH", {
        "symbol": "PRCH", "status": "available", "daily_as_of": "2026-12-24",
        "playbooks": [{
            "id": "lpb", "match": False, "near_miss": True,
            "rules": [{"rule": "Published RS", "observed": 86, "required": ">= 90", "pass": False}],
        }],
    })
    assert pb is not None and pb.kind == "playbook_evaluation"
    assert len(pb.playbooks) == 1 and pb.playbooks[0].rules[0].passed is False

    bad = build_inline_card(0, "ticker_technicals", "PRCH", "malformed")
    assert bad is not None and bad.status == "unavailable"


@pytest.mark.asyncio
async def test_stream_turn_emits_progress_and_inline_cards_before_deltas(runtime):  # noqa: F811
    client, app, _, _ = runtime
    await client.put("/agent/key", json={"key": CANARY})

    async def fake_call(name, args):
        if name == "market_quote":
            return {"symbol": args["symbol"], "status": "available", "bid": 135.1, "ask": 135.2,
                    "market_data_type": "live", "entry_data_eligible": True, "freshness": "fresh"}
        return {"symbol": args["symbol"], "status": "available", "daily_as_of": "2026-12-24",
                "playbooks": [{"id": "bo", "match": True, "near_miss": False,
                               "rules": [{"rule": "Volume", "observed": "2.1x", "required": ">= 1.5x", "pass": True}]}]}

    app.state.agent_mcp = NS(call=fake_call)
    step = [0]

    def sse_upstream(_request):
        step[0] += 1
        if step[0] == 1:
            sse = (
                'data: {"type":"response.output_item.done","item":{"type":"function_call","name":"market_quote","arguments":"{\\"symbol\\":\\"NVDA\\"}"}}\n\n'
                'data: {"type":"response.output_item.done","item":{"type":"function_call","name":"playbook_evaluation","arguments":"{\\"symbol\\":\\"NVDA\\",\\"playbook_id\\":\\"bo\\"}"}}\n\n'
                'data: {"type":"response.completed"}\n\n'
            )
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse.encode())
        sse = (
            f'data: {{"type":"response.output_text.delta","delta":"NVDA breakout matches ({CANARY})."}}\n\n'
            'data: {"type":"response.completed"}\n\n'
        )
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse.encode())

    app.state.agent_provider = Provider(transport=httpx.MockTransport(sse_upstream))
    resp = await client.post("/agent/turn/stream", json={
        "message": "Check NVDA quote and breakout playbook",
        "connection": OPENAI_CONNECTION,
        "workspace": {"symbol": "NVDA"},
    })
    assert resp.status_code == 200
    assert CANARY not in resp.text
    chunks = [json.loads(line) for line in resp.text.strip().splitlines()]
    types = [c["type"] for c in chunks]
    assert types == ["progress", "card", "progress", "progress", "card", "progress", "delta", "done"]
    assert chunks[0]["progress"]["state"] == "running"
    assert chunks[1]["card"]["kind"] == "market_quote" and chunks[1]["id"] == "card-0-market_quote-NVDA"
    assert chunks[2]["progress"]["state"] == "done"
    assert chunks[4]["card"]["kind"] == "playbook_evaluation" and chunks[4]["card"]["playbooks"][0]["rules"][0]["passed"] is True
    assert chunks[-1]["reply"]["status"] == "answered"


@pytest.mark.asyncio
async def test_blocked_tool_call_emits_no_progress_or_cards(runtime):  # noqa: F811
    client, app, _, _ = runtime
    await client.put("/agent/key", json={"key": CANARY})
    app.state.agent_mcp = NS(call=lambda *_a: None)

    def sse_upstream(_request):
        sse = (
            'data: {"type":"response.output_item.done","item":{"type":"function_call","name":"place_order","arguments":"{\\"symbol\\":\\"NVDA\\"}"}}\n\n'
            'data: {"type":"response.completed"}\n\n'
        )
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse.encode())

    app.state.agent_provider = Provider(transport=httpx.MockTransport(sse_upstream))
    resp = await client.post("/agent/turn/stream", json={
        "message": "Check NVDA", "connection": OPENAI_CONNECTION, "workspace": {"symbol": "NVDA"},
    })
    chunks = [json.loads(line) for line in resp.text.strip().splitlines()]
    assert [c["type"] for c in chunks] == ["done"]
    assert chunks[0]["reply"]["status"] == "blocked"
