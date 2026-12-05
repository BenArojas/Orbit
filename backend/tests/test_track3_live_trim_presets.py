"""Track 3 tests: structural stop presets, partial trim stop sync, R-multiples, and total open risk."""
from decimal import Decimal
from types import SimpleNamespace

from domain.stop_presets import compute_holding_protect_presets, compute_trade_stop_presets
from services.live_snapshot import _apply_total_open_risk
from services.live_trade_card import _r_ratio
from services.plan_live_actions import _allocate_surviving_stops


def test_trade_stop_presets_long_and_short():
    presets = compute_trade_stop_presets(
        direction="long",
        tick=Decimal("0.01"),
        current_stop=Decimal("98.00"),
        current_px=Decimal("104.00"),
        avg_entry=Decimal("100.00"),
        initial_stop=Decimal("98.00"),
        prior_5m=Decimal("102.50"),
        ema_9=Decimal("101.25"),
        vwap=Decimal("97.50"),
    )
    by_id = {p["id"]: p for p in presets}
    assert by_id["prior_5m"]["eligible"] is True
    assert by_id["prior_5m"]["price"] == "102.50"
    assert by_id["vwap"]["eligible"] is False
    assert by_id["plus_1r"]["price"] == "102.00"
    assert by_id["plus_1r"]["eligible"] is True

    short_presets = compute_trade_stop_presets(
        direction="short",
        tick=Decimal("0.01"),
        current_stop=Decimal("102.00"),
        current_px=Decimal("96.00"),
        avg_entry=Decimal("100.00"),
        initial_stop=Decimal("102.00"),
        prior_5m=Decimal("98.50"),
    )
    s_by_id = {p["id"]: p for p in short_presets}
    assert s_by_id["prior_5m"]["eligible"] is True
    assert s_by_id["plus_0_5r"]["price"] == "99.00"


def test_holding_protect_presets():
    presets = compute_holding_protect_presets(
        market_price=Decimal("100.00"),
        atr_14=Decimal("2.50"),
        ema_21=Decimal("96.00"),
        swing_low=Decimal("94.20"),
    )
    ids = [p["id"] for p in presets]
    assert ids == ["atr_1x", "ema_21", "swing_low", "pct_5"]
    assert presets[0]["price"] == "97.50"
    assert presets[3]["price"] == "95.00"


def test_allocate_surviving_stops_exact_quantity_sync():
    stops = [
        SimpleNamespace(order_id=1, order_ref="ref1", quantity=50),
        SimpleNamespace(order_id=2, order_ref="ref2", quantity=50),
    ]
    alloc_75 = _allocate_surviving_stops(stops, 75)
    assert [(o.order_id, q) for o, q in alloc_75] == [(1, 50), (2, 25)]

    alloc_40 = _allocate_surviving_stops(stops, 40)
    assert [(o.order_id, q) for o, q in alloc_40] == [(1, 40), (2, 0)]


def test_r_ratio_and_total_open_risk():
    assert _r_ratio(Decimal("250.00"), Decimal("500.00")) == 0.5
    assert _r_ratio(Decimal("-125.00"), Decimal("500.00")) == -0.25

    summary = {"account_value": "50000.00"}
    trades = [{"open_risk_at_stop": "300.00"}]
    holdings = [
        {"is_orbit": False, "is_option": False, "protection_status": "protected", "market_price": "100.00", "stop_price": "95.00", "quantity": 40},
        {"is_orbit": False, "is_option": True, "at_risk_value": "200.00"},
    ]
    _apply_total_open_risk(summary, trades, holdings)
    assert summary["total_open_risk_at_stops"] == "700.00"
    assert summary["total_open_risk_pct"] == 1.4


def test_trail_widening_guard_and_duplicate_trim_and_adopt_guards():
    import pytest
    from services.plan_live_actions import (
        _assert_trail_does_not_widen,
        _find_adoptable_position,
        _validate_trim_context,
    )
    from services.plan_store import PlanConflict

    # Long: price 100, current stop 98 -> 5% trail (effective 95) widens risk and must fail.
    with pytest.raises(PlanConflict):
        _assert_trail_does_not_widen(
            direction="long", current_stop=Decimal("98"), current_px=Decimal("100"),
            trail_amount=None, trail_percent=Decimal("5"),
        )
    # Long: price 100, current stop 98 -> 1% trail (effective 99) tightens and is allowed.
    _assert_trail_does_not_widen(
        direction="long", current_stop=Decimal("98"), current_px=Decimal("100"),
        trail_amount=None, trail_percent=Decimal("1"),
    )

    # Duplicate unreconciled partial trim must fail.
    dup_ctx = {
        "connected": True,
        "draft": SimpleNamespace(instrument="stock"),
        "open_qty": Decimal("100"),
        "sold": Decimal("0"),
        "events": [{"kind": "partial_trim", "payload": {"open_qty_at_trim": "100", "sold_at_trim": "0"}}],
    }
    with pytest.raises(PlanConflict):
        _validate_trim_context(dup_ctx, "0.25")

    # Adopting a holding that already has an active protective stop must fail.
    recon = SimpleNamespace(
        positions=[SimpleNamespace(conid=265598, position=50, sec_type="STK", avg_cost=180.0, symbol="AAPL")],
        open_orders=[SimpleNamespace(conid=265598, side="SELL", stop_price=175.0)],
    )
    with pytest.raises(PlanConflict):
        _find_adoptable_position(recon, 265598)
