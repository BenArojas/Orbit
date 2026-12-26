"""Unit tests for Track 4 <1s streaming price & VWAP alert engine."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from services.db import DatabaseService
from services.scanner import ScannerService
from services.stream_alert_engine import StreamAlertEngine, is_stream_eligible_rule


def test_stream_eligibility_distinguishes_price_vwap_from_indicator_rules():
    price_rule = {
        "id": 1, "enabled": True, "conid": 265598, "watchlist_name": None,
        "conditions": [{"indicator": "close", "condition": "above", "threshold": 200.0}],
    }
    vwap_rule = {
        "id": 2, "enabled": True, "conid": 265598, "watchlist_name": None,
        "conditions": [{"indicator": "vwap", "condition": "crosses_above", "threshold": 0.0}],
    }
    rsi_rule = {
        "id": 3, "enabled": True, "conid": 265598, "watchlist_name": None,
        "conditions": [{"indicator": "rsi", "condition": "below", "threshold": 30.0}],
    }
    assert is_stream_eligible_rule(price_rule) is True
    assert is_stream_eligible_rule(vwap_rule) is True
    assert is_stream_eligible_rule(rsi_rule) is False


@pytest.mark.asyncio
async def test_stream_alert_engine_fires_on_price_cross_tick():
    recorded = []

    async def _record_hit(rule, target, values):
        recorded.append((rule["id"], target["conid"], values))
        return True

    rule = {
        "id": 11, "name": "AAPL > 200", "enabled": True, "conid": 265598, "symbol": "AAPL",
        "watchlist_name": None,
        "conditions": [{"indicator": "close", "condition": "crosses_above", "threshold": 200.0}],
    }
    adapter = SimpleNamespace(_quote_pool=None, is_connected=lambda: False)
    db = SimpleNamespace(get_trigger_rules=lambda enabled_only=True: None)
    scanner = SimpleNamespace(_record_hit=_record_hit)
    engine = StreamAlertEngine(adapter, db, scanner)
    engine._rules_by_conid = {265598: [rule]}

    # First tick below threshold sets previous scalar
    fired1 = await engine.evaluate_tick(265598, SimpleNamespace(last=199.5, bid=199.4, ask=199.6, close=198.0, volume=1000))
    assert fired1 == 0
    # Second tick crosses above 200.0 immediately (<1s)
    fired2 = await engine.evaluate_tick(265598, SimpleNamespace(last=200.25, bid=200.2, ask=200.3, close=198.0, volume=1500))
    assert fired2 == 1
    assert recorded[0][0] == 11
    assert recorded[0][2][0]["actual_value"] == 200.25

    # VWAP resets cleanly when session volume rolls over
    assert engine._update_vwap(99999, 100.0, 1_000_000.0) == 100.0
    assert engine._update_vwap(99999, 120.0, 1_000.0) == 120.0

    # Inactive stream tasks do not suppress polling fallback
    assert engine.active_rule_ids() == set()


def _tick(price: float, volume: float = 1000.0) -> SimpleNamespace:
    return SimpleNamespace(last=price, bid=price - 0.05, ask=price + 0.05, close=price, volume=volume)


@pytest.mark.asyncio
async def test_stream_alert_clears_once_per_miss_streak_and_resets_after_fire():
    clear_mock = AsyncMock()
    recorded: list[int] = []

    async def _record_hit(rule, target, values):
        recorded.append(rule["id"])
        return True

    rule = {
        "id": 21, "revision": 1, "name": "AAPL > 200", "enabled": True,
        "conid": 265598, "symbol": "AAPL", "watchlist_name": None,
        "conditions": [{"indicator": "close", "condition": "above", "threshold": 200.0}],
    }
    adapter = SimpleNamespace(_quote_pool=None, is_connected=lambda: False)
    db = SimpleNamespace(clear_trigger_match=clear_mock)
    scanner = SimpleNamespace(_record_hit=_record_hit)
    engine = StreamAlertEngine(adapter, db, scanner)
    engine._rules_by_conid = {265598: [rule]}

    # Startup safety: first non-matching tick clears potentially persisted match state
    assert await engine.evaluate_tick(265598, _tick(199.0)) == 0
    assert clear_mock.await_count == 1

    # Next 100 non-matching ticks issue 0 redundant clear_trigger_match calls
    for i in range(100):
        assert await engine.evaluate_tick(265598, _tick(198.0 + (i % 2) * 0.1, 1001 + i)) == 0
    assert clear_mock.await_count == 1

    # Rule fires, then next miss clears exactly once so subsequent misses stay quiet
    assert await engine.evaluate_tick(265598, _tick(201.0, 2000)) == 1
    assert recorded == [21]
    assert await engine.evaluate_tick(265598, _tick(199.0, 2001)) == 0
    assert clear_mock.await_count == 2
    for i in range(50):
        assert await engine.evaluate_tick(265598, _tick(198.5, 2002 + i)) == 0
    assert clear_mock.await_count == 2


@pytest.mark.asyncio
async def test_stream_alert_startup_clears_persisted_match_and_recrosses_in_sqlite(tmp_path):
    db_path = str(tmp_path / "stream_alerts.db")
    db = DatabaseService(db_path)
    await db.initialize()
    try:
        rule_id = await db.create_trigger_rule(
            name="AAPL > 200", watchlist_name=None, conid=265598, symbol="AAPL",
            template_id=None, ibkr_mirror_target=None, timeframe="1m",
            scan_interval_seconds=60, enabled=True,
            conditions=[{"indicator": "close", "condition": "above", "threshold": 200.0}],
        )
        # Simulate prior session where alert fired (matched=1 persisted in SQLite)
        hit_id = await db.record_trigger_hit(
            rule_id=rule_id, conid=265598, symbol="AAPL", dedup_key="seed",
            condition_values=[], rule_revision=1, watchlist_name=None,
            repeat_on_transition=True,
        )
        assert hit_id is not None

        adapter = SimpleNamespace(_quote_pool=None, is_connected=lambda: False)
        scanner = ScannerService(ibkr=MagicMock(), db=db)
        engine = StreamAlertEngine(adapter, db, scanner)
        await engine.refresh_rules()

        # First miss clears matched=1 -> matched=0 in SQLite (1 write)
        seq_before = db._write_seq
        assert await engine.evaluate_tick(265598, _tick(195.0, 100)) == 0
        assert db._write_seq - seq_before == 1

        # Next 100 misses trigger 0 SQLite writes
        for i in range(100):
            assert await engine.evaluate_tick(265598, _tick(196.0, 101 + i)) == 0
        assert db._write_seq - seq_before == 1

        # Re-crossing fires a new episode
        assert await engine.evaluate_tick(265598, _tick(201.0, 500)) == 1
        # Fresh miss clears once, next 20 misses trigger 0 writes
        seq_after_fire = db._write_seq
        assert await engine.evaluate_tick(265598, _tick(195.0, 501)) == 0
        assert db._write_seq - seq_after_fire == 1
        for i in range(20):
            assert await engine.evaluate_tick(265598, _tick(195.0, 502 + i)) == 0
        assert db._write_seq - seq_after_fire == 1

        # Fresh engine + direct DbTriggerHits calls also skip SQLite writes via cache
        seq_cache = db._write_seq
        for _ in range(20):
            await db.clear_trigger_match(rule_id, 1, 265598)
        assert db._write_seq - seq_cache == 0

        # Restart DB: hydration preserves matched=0 with 0 writes
        await db.close()
        db = DatabaseService(db_path)
        await db.initialize()
        seq_restart = db._write_seq
        await db.clear_trigger_match(rule_id, 1, 265598)
        assert db._write_seq - seq_restart == 0
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_stream_alert_stop_cleans_up_per_conid_state():
    unpinned: list[tuple[int, str]] = []
    pool = SimpleNamespace(unpin=lambda conid, owner: unpinned.append((conid, owner)))
    adapter = SimpleNamespace(_quote_pool=pool, is_connected=lambda: True)
    db = SimpleNamespace(clear_trigger_match=AsyncMock())
    scanner = SimpleNamespace(_record_hit=AsyncMock(return_value=False))
    engine = StreamAlertEngine(adapter, db, scanner)

    conid_a, conid_b = 111, 222
    engine._prev_scalars[(conid_a, "close")] = 100.0
    engine._prev_scalars[(conid_a, "vwap")] = 0.5
    engine._prev_scalars[(conid_b, "close")] = 200.0
    engine._vwap_accum[conid_a] = (1000.0, 10.0, 10.0)
    engine._vwap_accum[conid_b] = (2000.0, 10.0, 10.0)
    engine._cleared_rules = {(1, 1, conid_a), (2, 1, conid_b)}
    engine._tasks[conid_a] = asyncio.create_task(asyncio.sleep(60))

    await engine._stop_conid_stream(conid_a)

    assert unpinned == [(conid_a, "stream_alerts")]
    assert (conid_a, "close") not in engine._prev_scalars
    assert (conid_a, "vwap") not in engine._prev_scalars
    assert conid_a not in engine._vwap_accum
    assert (1, 1, conid_a) not in engine._cleared_rules
    # Unrelated conid state remains untouched
    assert engine._prev_scalars[(conid_b, "close")] == 200.0
    assert conid_b in engine._vwap_accum
    assert (2, 1, conid_b) in engine._cleared_rules


@pytest.mark.asyncio
async def test_db_clear_trigger_match_concurrent_with_record_hit(tmp_path):
    db = DatabaseService(str(tmp_path / "concurrent.db"))
    await db.initialize()
    try:
        rule_id = await db.create_trigger_rule(
            name="Concurrent", watchlist_name=None, conid=777, symbol="CON",
            template_id=None, ibkr_mirror_target=None, timeframe="1m",
            scan_interval_seconds=60, enabled=True,
            conditions=[{"indicator": "close", "condition": "above", "threshold": 10.0}],
        )
        # Prime cleared state in DB and cache
        await db.clear_trigger_match(rule_id, 1, 777)
        hit_id = await db.record_trigger_hit(
            rule_id=rule_id, conid=777, symbol="CON", dedup_key="c1",
            condition_values=[], rule_revision=1, watchlist_name=None,
            repeat_on_transition=True,
        )
        assert hit_id is not None
        # Concurrent clear + hit should never leave cache claiming cleared when DB has matched=1
        await asyncio.gather(
            db.clear_trigger_match(rule_id, 1, 777),
            db.record_trigger_hit(
                rule_id=rule_id, conid=777, symbol="CON", dedup_key="c2",
                condition_values=[], rule_revision=1, watchlist_name=None,
                repeat_on_transition=True,
            ),
        )
        # Force a clear and verify DB state converges to matched=0 and allows a fresh hit
        await db.clear_trigger_match(rule_id, 1, 777)
        row = (await db.fetch_all(
            "SELECT matched FROM trigger_match_state WHERE rule_id=? AND rule_revision=? AND conid=?",
            (rule_id, 1, 777),
        ))[0]
        assert row["matched"] == 0
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_stream_alert_revision_bump_invalidates_cleared_state(tmp_path):
    db = DatabaseService(str(tmp_path / "rev.db"))
    await db.initialize()
    try:
        rule_id = await db.create_trigger_rule(
            name="Rev", watchlist_name=None, conid=333, symbol="REV",
            template_id=None, ibkr_mirror_target=None, timeframe="1m",
            scan_interval_seconds=60, enabled=True,
            conditions=[{"indicator": "close", "condition": "above", "threshold": 50.0}],
        )
        adapter = SimpleNamespace(_quote_pool=None, is_connected=lambda: False)
        scanner = ScannerService(ibkr=MagicMock(), db=db)
        engine = StreamAlertEngine(adapter, db, scanner)
        await engine.refresh_rules()

        await engine.evaluate_tick(333, _tick(40.0, 100))
        assert (rule_id, 1, 333) in engine._cleared_rules

        # Bump revision via condition update
        await db.update_trigger_rule(
            rule_id,
            conditions=[{"indicator": "close", "condition": "above", "threshold": 60.0}],
        )
        await engine.refresh_rules()
        assert (rule_id, 1, 333) not in engine._cleared_rules
        assert (rule_id, 2, 333) not in engine._cleared_rules

        seq_before = db._write_seq
        assert await engine.evaluate_tick(333, _tick(55.0, 101)) == 0
        assert db._write_seq - seq_before == 1
        assert (rule_id, 2, 333) in engine._cleared_rules
        assert await engine.evaluate_tick(333, _tick(65.0, 102)) == 1
    finally:
        await db.close()
