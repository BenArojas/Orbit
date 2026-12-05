"""Unit tests for Track 4 catalysts, SQLite daily cache, ORB confirmation, and swing earnings guard."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from models.catalysts import CatalystSnapshot
from models.plan_engine import GuardSettings, PlanDraft
from services.catalyst_service import CatalystService, evaluate_orb_catalyst
from services.db import DatabaseService
from services.plan_analysis import playbook_evidence
from services.plan_preflight import _earnings_guard_check


@pytest.mark.asyncio
async def test_catalyst_service_uses_wsh_primary_and_daily_sqlite_cache():
    db = DatabaseService(db_path=":memory:")
    await db.initialize()
    wsh_calls = 0

    async def fetch_wsh(conid: int):
        nonlocal wsh_calls
        wsh_calls += 1
        return ("2026-12-08", "2026-12-15")

    async def fetch_news(conid: int):
        return (2, "Company beats estimates")

    adapter = SimpleNamespace(
        _catalysts=SimpleNamespace(fetch_wsh_dates=fetch_wsh, fetch_recent_news=fetch_news)
    )
    now = datetime(2026, 12, 5, 14, 0, tzinfo=timezone.utc)
    svc = CatalystService(adapter, db, calendar_fetcher=lambda _s: None, now_fn=lambda: now)

    first = await svc.get_catalyst(265598, "AAPL")
    assert first.source == "ibkr_wsh"
    assert first.days_to_earnings == 3
    assert first.has_orb_catalyst is True
    assert wsh_calls == 1

    # Second lookup same day reads SQLite cache
    second = await svc.get_catalyst(265598, "AAPL")
    assert second.earnings_date == "2026-12-08"
    assert wsh_calls == 1
    await db.close()


@pytest.mark.asyncio
async def test_catalyst_service_labels_unavailable_honestly():
    db = DatabaseService(db_path=":memory:")
    await db.initialize()

    async def none_async(*_args, **_kwargs):
        return None

    adapter = SimpleNamespace(
        _catalysts=SimpleNamespace(fetch_wsh_dates=none_async, fetch_recent_news=none_async)
    )
    svc = CatalystService(adapter, db, calendar_fetcher=none_async)
    snap = await svc.get_catalyst(999, "NOINFO")
    assert snap.source == "unavailable"
    assert snap.earnings_status == "unavailable"
    assert snap.earnings_date is None
    assert snap.has_orb_catalyst is None
    await db.close()


def test_orb_catalyst_confirmation_passes_on_news_or_earnings():
    snap = CatalystSnapshot(
        conid=1, symbol="NVDA", earnings_date="2026-12-05", days_to_earnings=0,
        earnings_status="available", source="ibkr_wsh", as_of="2026-12-05T14:00:00Z",
    )
    passed, detail = evaluate_orb_catalyst(snap)
    assert passed is True
    assert "Earnings" in detail

    daily = [{"date": "2026-12-04", "o": 100, "h": 102, "l": 99, "c": 101, "v": 1_000_000}]
    intraday = [
        {"t": int(datetime(2026, 12, 5, 14, 30, tzinfo=timezone.utc).timestamp() * 1000), "o": 104, "h": 105, "l": 103, "c": 104.5, "v": 100_000},
        {"t": int(datetime(2026, 12, 5, 14, 35, tzinfo=timezone.utc).timestamp() * 1000), "o": 104.5, "h": 105.5, "l": 104, "c": 105.2, "v": 120_000},
        {"t": int(datetime(2026, 12, 5, 14, 40, tzinfo=timezone.utc).timestamp() * 1000), "o": 105.2, "h": 106, "l": 105, "c": 105.8, "v": 130_000},
        {"t": int(datetime(2026, 12, 5, 14, 45, tzinfo=timezone.utc).timestamp() * 1000), "o": 105.8, "h": 107, "l": 105.5, "c": 106.5, "v": 150_000},
    ]
    indicators = {
        "sma_50": {"value": 95.0}, "sma_200": {"value": 90.0},
        "weekly_ema_8": {"value": 98.0}, "weekly_ema_9": {"value": 97.5},
        "session_vwap": {"value": 105.0},
    }
    evals = playbook_evidence(daily, [], indicators, posture="healthy", intraday=intraday, spread=0.01, catalyst=snap)
    orb = next(e for e in evals if e["id"] == "orb")
    assert orb["match"] is True
    cat_rule = next(r for r in orb["rules"] if r["rule"] == "news_or_earnings_gap")
    assert cat_rule["pass"] is True


@pytest.mark.asyncio
async def test_swing_earnings_guard_warn_and_block_modes():
    db = DatabaseService(db_path=":memory:")
    await db.initialize()
    await db.upsert_cached_catalyst(
        conid=265598, symbol="AAPL", earnings_date="2026-12-07", ex_dividend_date=None,
        earnings_status="available", dividend_status="unavailable",
        source="ibkr_wsh", fetched_date="2026-12-05", payload={},
    )
    engine = SimpleNamespace(db=db)
    draft = PlanDraft(
        conid=265598, entry=Decimal("100"), stop=Decimal("95"),
        targets=[Decimal("110")], risk_budget=Decimal("200"), horizon="swing",
    )
    now = datetime(2026, 12, 5, 15, 0, tzinfo=timezone.utc)

    reasons_warn: list[str] = []
    warnings = await _earnings_guard_check(engine, draft, GuardSettings(earnings_guard_days=3, earnings_guard_mode="warn"), now, reasons_warn)
    assert warnings == ["earnings_window"]
    assert reasons_warn == []

    reasons_block: list[str] = []
    warnings_block = await _earnings_guard_check(engine, draft, GuardSettings(earnings_guard_days=3, earnings_guard_mode="block"), now, reasons_block)
    assert reasons_block == ["earnings_window"]
    assert warnings_block == []
    await db.close()
