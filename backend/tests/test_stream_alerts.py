"""Unit tests for Track 4 <1s streaming price & VWAP alert engine."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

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
