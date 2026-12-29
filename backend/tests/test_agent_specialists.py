"""Tests for Thread 3 Feature #6: LangGraph parallel specialist investigation."""
from __future__ import annotations

import json
from datetime import date, timedelta
from types import SimpleNamespace

import httpx
import pytest

from domain.agent_specialists import (
    aggregate_verdict,
    parse_specialist_args,
    score_catalyst_section,
    score_playbook_section,
    score_portfolio_risk_section,
)
from models.agent_specialists import SpecialistSection
from services.agent_provider import Provider
from services.agent_specialist_graph import stream_specialist_investigation
from tests.test_agent_runtime import CANARY, OPENAI_CONNECTION, runtime  # noqa: F401


def _parse_ndjson(raw: str) -> list[dict]:
    return [json.loads(line) for line in raw.splitlines() if line.strip()]


def test_parse_specialist_args_validates_symbol_and_defaults():
    parsed = parse_specialist_args(json.dumps({"symbol": "nvda", "playbook_id": "lpb", "focus": "full"}))
    assert parsed is not None
    assert parsed.symbol == "NVDA"
    assert parsed.playbook_id == "lpb"
    assert parsed.focus == "full"
    assert parse_specialist_args(json.dumps({"symbol": "bad symbol!"})) is None
    assert parse_specialist_args("not-json") is None


def test_domain_scoring_and_verdict_aggregation():
    pb = score_playbook_section({
        "status": "available",
        "market_posture": "healthy",
        "rs_percentile": 94.2,
        "playbooks": [{"id": "lpb", "match": True, "near_miss": False}],
    })
    assert pb.severity == "clear"
    cat = score_catalyst_section({
        "source": "calendar_cache",
        "earnings_date": "2027-01-02",
        "days_to_earnings": 1,
        "recent_news_count_24h": 3,
        "latest_headline": "NVDA announces next-gen datacenter rack",
    })
    assert cat.severity == "risk"
    assert "Earnings in 1 day" in cat.headline
    risk_priv = score_portfolio_risk_section("NVDA", share_positions=False, positions=[{"symbol": "NVDA"}])
    assert risk_priv.severity == "private" and risk_priv.privacy_gated is True
    verdict, summary = aggregate_verdict([pb, cat, risk_priv])
    assert verdict == "high_risk"
    assert "Catalysts" in summary


@pytest.mark.asyncio
async def test_parallel_specialist_graph_respects_privacy_and_emits_progress(runtime):  # noqa: F811
    _, app, _, _ = runtime
    await app.state.db.upsert_cached_conid("NVDA", "STK", 4815747)
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    await app.state.db.upsert_cached_catalyst(
        conid=4815747,
        symbol="NVDA",
        earnings_date=tomorrow,
        ex_dividend_date=None,
        earnings_status="available",
        dividend_status="none_scheduled",
        source="calendar_cache",
        fetched_date=date.today().isoformat(),
        payload={},
    )

    class StubMcp:
        async def call(self, name: str, args: dict):
            assert name == "playbook_evaluation"
            return {
                "symbol": args["symbol"],
                "status": "available",
                "daily_as_of": "2026-12-29",
                "market_posture": "healthy",
                "rs_percentile": 92.0,
                "playbooks": [{"id": "lpb", "match": True, "near_miss": False}],
            }

    app.state.tws_adapter = SimpleNamespace(
        is_connected=lambda: True,
        get_reconciliation=lambda: SimpleNamespace(
            positions=[SimpleNamespace(symbol="NVDA", conid=4815747, position=50, market_value=7000)]
        ),
    )

    chunks = []
    final_payload = None
    async for kind, val in stream_specialist_investigation(
        state=app.state,
        db=app.state.db,
        mcp=StubMcp(),
        raw_args=json.dumps({"symbol": "NVDA", "playbook_id": "lpb", "focus": "full"}),
        share_positions=False,
        memory_level=0,
        index=0,
    ):
        if kind == "chunk":
            chunks.append(val)
        else:
            final_payload = val

    progress_ids = {c.progress.id for c in chunks if c.type == "progress" and c.progress}
    assert progress_ids == {
        "progress-0-spec-playbooks",
        "progress-0-spec-catalysts",
        "progress-0-spec-portfolio_risk",
        "progress-0-spec-memory",
    }
    cards = [c.card for c in chunks if c.type == "card" and c.card]
    assert len(cards) == 1
    card = cards[0]
    assert card.kind == "specialist_investigation"
    assert card.verdict == "high_risk"
    assert card.shared_positions is False
    assert card.used_memory is False
    by_spec = {s.specialist: s for s in card.sections}
    assert by_spec["playbooks"].severity == "clear"
    assert by_spec["catalysts"].severity == "risk"
    assert by_spec["portfolio_risk"].severity == "private"
    assert by_spec["memory"].severity == "private"
    # Privacy check: private sections must not leak position details to model_payload.
    assert final_payload is not None
    assert "NVDA" in final_payload["symbol"]
    risk_payload = next(s for s in final_payload["sections"] if s["specialist"] == "portfolio_risk")
    assert risk_payload["details"] == []


@pytest.mark.asyncio
async def test_stream_turn_dispatches_specialist_investigation_end_to_end(runtime):  # noqa: F811
    client, app, _, _ = runtime
    await client.put("/agent/key", json={"key": CANARY})
    await app.state.db.upsert_cached_conid("AAPL", "STK", 265598)
    await app.state.db.upsert_cached_catalyst(
        conid=265598,
        symbol="AAPL",
        earnings_date="2027-02-01",
        ex_dividend_date=None,
        earnings_status="available",
        dividend_status="none_scheduled",
        source="calendar_cache",
        fetched_date=date.today().isoformat(),
        payload={},
    )

    call_count = 0

    def upstream(request):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            sse = (
                'data: {"type":"response.output_item.done","item":{"type":"function_call",'
                '"name":"run_specialist_investigation",'
                '"arguments":"{\\"symbol\\":\\"AAPL\\",\\"playbook_id\\":null,\\"focus\\":\\"full\\"}"}}\n\n'
                'data: {"type":"response.completed"}\n\n'
            )
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse.encode())
        sse = (
            'data: {"type":"response.output_text.delta","delta":"AAPL checks completed with no earnings conflict."}\n\n'
            'data: {"type":"response.completed"}\n\n'
        )
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse.encode())

    app.state.agent_provider = Provider(transport=httpx.MockTransport(upstream))
    resp = await client.post("/agent/turn/stream", json={
        "message": "Run a full pre-trade specialist check on AAPL",
        "connection": OPENAI_CONNECTION,
        "workspace": {"symbol": "AAPL"},
    })
    assert resp.status_code == 200
    events = _parse_ndjson(resp.text)
    cards = [e["card"] for e in events if e.get("type") == "card"]
    assert len(cards) == 1
    assert cards[0]["kind"] == "specialist_investigation"
    assert cards[0]["symbol"] == "AAPL"
    done = next(e["reply"] for e in events if e.get("type") == "done")
    assert done["status"] == "answered"
    assert "AAPL checks completed" in done["content"]


@pytest.mark.asyncio
async def test_live_product_data_and_catalysts_wiring_plus_worker_isolation(runtime):  # noqa: F811
    from exceptions import IBKRConnectionError
    from models.catalysts import CatalystSnapshot

    _, app, _, _ = runtime
    tomorrow = (date.today() + timedelta(days=1)).isoformat()

    class StubProductData:
        async def get_conid(self, symbol: str, sec_type: str = "STK") -> int:
            assert symbol == "MSFT" and sec_type == "STK"
            return 272093

    class StubCatalysts:
        async def get_catalyst(self, conid: int, *, symbol: str | None = None) -> CatalystSnapshot:
            assert conid == 272093 and symbol == "MSFT"
            return CatalystSnapshot(
                conid=272093,
                symbol="MSFT",
                earnings_date=tomorrow,
                days_to_earnings=1,
                earnings_status="available",
                recent_news_count_24h=2,
                latest_headline="MSFT cloud revenue beats estimates",
                source="ibkr_wsh",
                as_of="2026-12-29T18:00:00+00:00",
            )

    class FailingMcp:
        async def call(self, name: str, args: dict):
            raise IBKRConnectionError("TWS disconnected")

    app.state.product_data = StubProductData()
    app.state.catalysts = StubCatalysts()
    app.state.tws_adapter = SimpleNamespace(
        is_connected=lambda: True,
        get_reconciliation=lambda: SimpleNamespace(
            positions=[SimpleNamespace(symbol="MSFT", conid=272093, position=10, market_value=4200)]
        ),
    )

    chunks = []
    async for kind, val in stream_specialist_investigation(
        state=app.state,
        db=app.state.db,
        mcp=FailingMcp(),
        raw_args=json.dumps({"symbol": "MSFT", "playbook_id": None, "focus": "full"}),
        share_positions=True,
        memory_level=0,
        index=0,
    ):
        if kind == "chunk":
            chunks.append(val)

    card = next(c.card for c in chunks if c.type == "card" and c.card)
    by_spec = {s.specialist: s for s in card.sections}
    # Failing playbook worker degrades cleanly instead of crashing the stream.
    assert by_spec["playbooks"].severity == "unavailable"
    # Live product_data.get_conid + catalysts.get_catalyst populate earnings & 24h news.
    assert by_spec["catalysts"].severity == "risk"
    assert any("MSFT cloud revenue beats estimates" in line for line in by_spec["catalysts"].details)
    # Opt-in share_positions=True flags existing MSFT exposure.
    assert by_spec["portfolio_risk"].severity == "risk"
    assert "Already holding MSFT" in by_spec["portfolio_risk"].headline
    assert card.verdict == "high_risk"

