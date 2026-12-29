"""Unit tests for pure Themes scoring, extension, streak, and cluster logic."""
from __future__ import annotations

import datetime as dt

from domain.theme_clusters import detect_emerging_clusters
from domain.theme_scoring import (
    THEME_RS_WINDOWS,
    blended_excess_rs,
    build_equal_weight_basket,
    check_stage2,
    classify_stock_signal,
    classify_theme_alert,
    compute_extension_metrics,
    compute_weekly_streaks,
    detect_setup_tag,
    percentile_ranks,
    rs_line_new_high,
    theme_rank_score,
)


def _make_bars(
    days: int,
    start_price: float = 100.0,
    daily_step: float = 0.2,
    range_width: float = 1.5,
    volume: float = 1_000_000.0,
    override_tail: list[tuple[float, float, float, float]] | None = None,
) -> list[dict]:
    base_day = dt.date(2025, 1, 2)
    bars: list[dict] = []
    cur = base_day
    idx = 0
    while len(bars) < days:
        if cur.weekday() < 5:
            close = max(1.0, start_price + idx * daily_step)
            hi = close + range_width / 2
            lo = max(0.5, close - range_width / 2)
            ts = int(dt.datetime(cur.year, cur.month, cur.day, 21, tzinfo=dt.timezone.utc).timestamp() * 1000)
            bars.append({"t": ts, "o": close, "h": hi, "l": lo, "c": close, "v": volume})
            idx += 1
        cur += dt.timedelta(days=1)
    if override_tail:
        offset = len(bars) - len(override_tail)
        for i, (c, h, l, v) in enumerate(override_tail):
            bars[offset + i].update({"o": c, "c": c, "h": h, "l": l, "v": v})
    return bars


def test_extension_metrics_and_stage2() -> None:
    bars = _make_bars(220, start_price=100.0, daily_step=0.25, range_width=2.0)
    ext = compute_extension_metrics(bars)
    assert ext is not None
    assert ext["sma50_rising"] is True
    assert ext["atr_from_sma50"] > 0
    assert check_stage2(bars) is True


def test_blended_rs_and_weekly_streaks() -> None:
    spy = _make_bars(160, start_price=500.0, daily_step=0.1)
    leader = _make_bars(160, start_price=100.0, daily_step=0.6)
    laggard = _make_bars(160, start_price=100.0, daily_step=-0.1)

    rs_lead = blended_excess_rs(leader, spy, THEME_RS_WINDOWS)
    rs_lag = blended_excess_rs(laggard, spy, THEME_RS_WINDOWS)
    assert rs_lead is not None and rs_lag is not None and rs_lead > rs_lag

    pcts = percentile_ranks({"cyber": rs_lead, "lag": rs_lag})
    assert pcts["cyber"] == 99 and pcts["lag"] == 1
    assert rs_line_new_high(leader, spy) is True

    streaks = compute_weekly_streaks({"cyber": leader, "lag": laggard}, spy, top_n=1)
    assert streaks["cyber"][0] >= 5
    assert streaks["lag"][0] == 0


def test_stock_and_theme_classification() -> None:
    assert classify_theme_alert(30.0, 1.0, 0, trim_min_atr=5.0, breadth_floor_pct=45.0) == "exit"
    assert classify_theme_alert(75.0, 5.4, 8, trim_min_atr=5.0, breadth_floor_pct=45.0) == "extended"
    assert classify_theme_alert(75.0, 2.1, 8, trim_min_atr=5.0, breadth_floor_pct=45.0) == "normal"

    assert classify_stock_signal(
        theme_alert="normal", theme_rank=1, atr_from_sma50=1.2,
        sma50_rising=True, stage2_pass=True, is_held=False,
        entry_max_atr=2.0, trim_min_atr=5.0,
    ) == "entry_ready"
    assert classify_stock_signal(
        theme_alert="normal", theme_rank=1, atr_from_sma50=5.6,
        sma50_rising=True, stage2_pass=True, is_held=True,
        entry_max_atr=2.0, trim_min_atr=5.0,
    ) == "trim_strength"
    assert classify_stock_signal(
        theme_alert="exit", theme_rank=18, atr_from_sma50=1.0,
        sma50_rising=True, stage2_pass=True, is_held=True,
        entry_max_atr=2.0, trim_min_atr=5.0,
    ) == "theme_exit"
    assert classify_stock_signal(
        theme_alert="normal", theme_rank=2, atr_from_sma50=3.1,
        sma50_rising=True, stage2_pass=True, is_held=True,
        entry_max_atr=2.0, trim_min_atr=5.0,
    ) == "hold"


def test_setup_tag_detects_ur_and_tight_base() -> None:
    base = _make_bars(80, start_price=100.0, daily_step=0.2, range_width=3.0, volume=1_000_000)
    ext = compute_extension_metrics(base)
    assert ext is not None
    sma = ext["sma50"]
    ur_bars = _make_bars(
        80, start_price=100.0, daily_step=0.2, range_width=3.0, volume=1_000_000,
        override_tail=[
            (sma + 1, sma + 2, sma - 2, 1_000_000),
            (sma + 2, sma + 3, sma + 0.5, 1_200_000),
        ],
    )
    assert detect_setup_tag(ur_bars, sma, ext["atr14"]) == "50 SMA U&R reclaim"


def test_equal_weight_basket_and_emerging_clusters() -> None:
    s1 = _make_bars(70, start_price=50.0, daily_step=0.4)
    s2 = _make_bars(70, start_price=200.0, daily_step=0.8)
    basket = build_equal_weight_basket({"A": s1, "B": s2})
    assert len(basket) == 70
    assert basket[-1]["c"] > basket[0]["c"]

    rs_records = [
        {"symbol": "COHR", "sector": "Optical Networking", "published_percentile": 96},
        {"symbol": "LITE", "sector": "Optical Networking", "published_percentile": 94},
        {"symbol": "CIEN", "sector": "Optical Networking", "published_percentile": 91},
        {"symbol": "CRWD", "sector": "Cybersecurity", "published_percentile": 97},
    ]
    clusters = detect_emerging_clusters(rs_records, mapped_top_symbols={"CRWD"})
    assert len(clusters) == 1
    assert clusters[0]["label"] == "Optical Networking"
    assert clusters[0]["stock_count"] == 3


def test_theme_rank_score_penalizes_below_sma50() -> None:
    spy = _make_bars(160, start_price=500.0, daily_step=0.1)
    healthy = _make_bars(160, start_price=100.0, daily_step=0.35)
    # Strong earlier run that rolled over below its 50 SMA in the final 15 sessions
    broken = _make_bars(160, start_price=100.0, daily_step=0.45)
    peak = broken[-16]["c"]
    for i in range(15):
        c = peak - (i + 1) * 2.2
        broken[-15 + i].update({"o": c, "c": c, "h": c + 0.5, "l": c - 0.5})
    _, healthy_score = theme_rank_score(healthy, spy)
    raw_broken, broken_score = theme_rank_score(broken, spy)
    assert healthy_score is not None and raw_broken is not None and broken_score is not None
    assert broken_score < raw_broken
    assert healthy_score > broken_score
