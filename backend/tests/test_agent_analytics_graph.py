"""Tests for standalone LangGraph NL-to-SQL Review analytics workflow."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from models.agent_runtime import ProviderSelection
from services.agent_analytics_graph import stream_analytics_query
from services.agent_provider import ProviderResult
from services.analytics_snapshot import AnalyticsSnapshotStore
from services.db import DatabaseService


class _StubProvider:
    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.calls: list[dict] = []

    async def run(self, task, context, *, key, connection):
        self.calls.append({"task": task, "context": context})
        text = self._responses.pop(0)
        return ProviderResult(text=text, calls=())


@pytest.mark.asyncio
async def test_analytics_graph_retries_once_and_emits_line_chart_card(tmp_path):
    db = DatabaseService(":memory:")
    await db.initialize()
    for day, avg_r in [("2026-12-16", "0.8"), ("2026-12-17", "-0.4"), ("2026-12-18", "1.6")]:
        await db.upsert_agent_debrief(
            account_hash="acct-1",
            session_date=day,
            status="answered",
            content="Debrief",
            metrics={"closed_trades": 2, "average_r": avg_r},
            checks=[],
        )
    provider = _StubProvider([
        # Attempt 1: unsafe table -> rejected by Layer 1, triggers 1 bounded retry
        json.dumps({"title": "Bad", "sql": "SELECT * FROM settings", "preferred_view": "table"}),
        # Attempt 2: clean read-only query
        json.dumps({
            "title": "Daily Average R",
            "sql": "SELECT session_date, average_r FROM review_debriefs ORDER BY session_date ASC",
            "preferred_view": "line",
        }),
    ])
    state = SimpleNamespace(
        agent_provider=provider,
        analytics_snapshot=AnalyticsSnapshotStore(str(tmp_path / "analytics.db")),
    )
    try:
        args = json.dumps({"question": "Show my daily average R trend", "preferred_view": None})
        events = [
            ev async for ev in stream_analytics_query(
                state=state,
                db=db,
                raw_args=args,
                memory_level=1,
                index=0,
                connection=ProviderSelection(provider="openai"),
                key="sk-test",
            )
        ]
        assert len(provider.calls) == 2
        chunks = [v for k, v in events if k == "chunk"]
        cards = [c.card for c in chunks if c.type == "card" and c.card is not None]
        assert len(cards) == 1
        card = cards[0]
        assert card.kind == "review_analytics"
        assert card.status == "available"
        assert card.view == "line"
        assert card.chart is not None and card.chart.kind == "line"
        assert card.row_count == 3
        assert "LIMIT 200" in (card.sql or "").upper()
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_analytics_graph_respects_private_memory_level_zero(tmp_path):
    db = DatabaseService(":memory:")
    await db.initialize()
    provider = _StubProvider([])
    state = SimpleNamespace(
        agent_provider=provider,
        analytics_snapshot=AnalyticsSnapshotStore(str(tmp_path / "analytics.db")),
    )
    try:
        args = json.dumps({"question": "Average R by playbook", "preferred_view": "bar"})
        events = [
            ev async for ev in stream_analytics_query(
                state=state,
                db=db,
                raw_args=args,
                memory_level=0,
                index=0,
                connection=ProviderSelection(provider="openai"),
                key="sk-test",
            )
        ]
        cards = [v.card for k, v in events if k == "chunk" and v.type == "card"]
        assert len(cards) == 1
        assert cards[0].status == "unavailable"
        assert provider.calls == []
    finally:
        await db.close()
