"""Pure scoring, extension, Stage 2, and weekly streak math for Themes."""
from __future__ import annotations

import datetime as dt
import math
from typing import Any, Literal

from constants.themes_catalog import DEFAULT_ENTRY_MIN_ATR, TOP_LEADER_RANK_CUTOFF

ActionSignal = Literal["entry_ready", "trim_strength", "theme_exit", "hold", "wait"]
ThemeAlertState = Literal["normal", "extended", "exit"]

THEME_RS_WINDOWS: tuple[tuple[int, float], ...] = ((21, 0.20), (63, 0.35), (126, 0.25), (245, 0.20))
STOCK_RS_WINDOWS: tuple[tuple[int, float], ...] = ((63, 0.4), (126, 0.2), (189, 0.2), (252, 0.2))
BELOW_SMA50_PENALTY: float = 0.15
FALLING_SMA50_PENALTY: float = 0.08


def bar_day(bar: dict[str, Any]) -> str:
    return dt.datetime.fromtimestamp(bar["t"] / 1000, dt.timezone.utc).date().isoformat()


def sma_series(closes: list[float], period: int) -> list[float | None]:
    result: list[float | None] = []
    running = 0.0
    for idx, price in enumerate(closes):
        running += price
        if idx >= period:
            running -= closes[idx - period]
        result.append(running / period if idx >= period - 1 else None)
    return result


def atr14(bars: list[dict[str, Any]], period: int = 14) -> float | None:
    if len(bars) < period + 1:
        return None
    trs: list[float] = []
    for idx in range(1, len(bars)):
        hi, lo, prev_c = bars[idx]["h"], bars[idx]["l"], bars[idx - 1]["c"]
        trs.append(max(hi - lo, abs(hi - prev_c), abs(lo - prev_c)))
    avg = sum(trs[:period]) / period
    for tr in trs[period:]:
        avg = (avg * (period - 1) + tr) / period
    return avg if avg > 0 else None


def window_return(closes: list[float], lookback: int) -> float | None:
    if len(closes) <= lookback:
        return None
    base = closes[-(lookback + 1)]
    return ((closes[-1] - base) / base) if base > 0 else None


def blended_excess_rs(
    bars: list[dict[str, Any]],
    spy_bars: list[dict[str, Any]],
    windows: tuple[tuple[int, float], ...],
) -> float | None:
    asset_closes = [b["c"] for b in bars]
    spy_closes = [b["c"] for b in spy_bars]
    total_w = 0.0
    score = 0.0
    for days, weight in windows:
        a_ret = window_return(asset_closes, days)
        s_ret = window_return(spy_closes, days)
        if a_ret is None or s_ret is None:
            continue
        score += (a_ret - s_ret) * weight
        total_w += weight
    return (score / total_w) if total_w > 0 else None


def theme_rank_score(
    bars: list[dict[str, Any]],
    spy_bars: list[dict[str, Any]],
) -> tuple[float | None, float | None]:
    """Return (raw_excess_rs, gated_rank_score) applying the rising-50-SMA health gate."""
    raw = blended_excess_rs(bars, spy_bars, THEME_RS_WINDOWS)
    if raw is None:
        return None, None
    gated = raw
    if len(bars) >= 55:
        closes = [b["c"] for b in bars]
        smas = sma_series(closes, 50)
        cur_sma, prev_sma = smas[-1], smas[-6]
        if cur_sma is not None and closes[-1] < cur_sma:
            gated -= BELOW_SMA50_PENALTY
        if cur_sma is not None and prev_sma is not None and cur_sma <= prev_sma:
            gated -= FALLING_SMA50_PENALTY
    return raw, gated


def excess_return_pct(
    bars: list[dict[str, Any]], spy_bars: list[dict[str, Any]], lookback: int
) -> float | None:
    a_ret = window_return([b["c"] for b in bars], lookback)
    s_ret = window_return([b["c"] for b in spy_bars], lookback)
    if a_ret is None or s_ret is None:
        return None
    return round((a_ret - s_ret) * 100.0, 2)


def percentile_ranks(values: dict[str, float]) -> dict[str, int]:
    if not values:
        return {}
    ordered = sorted(values.items(), key=lambda item: item[1])
    total = len(ordered)
    if total == 1:
        return {ordered[0][0]: 99}
    return {
        key: max(1, min(99, int(round(1 + (idx / (total - 1)) * 98))))
        for idx, (key, _) in enumerate(ordered)
    }


def rs_line_new_high(
    bars: list[dict[str, Any]], spy_bars: list[dict[str, Any]], lookback: int = 63
) -> bool:
    spy_by_day = {bar_day(b): b["c"] for b in spy_bars if b["c"] > 0}
    ratios = [
        b["c"] / spy_by_day[bar_day(b)]
        for b in bars
        if bar_day(b) in spy_by_day and b["c"] > 0
    ]
    if len(ratios) < min(lookback, 20):
        return False
    window = ratios[-lookback:]
    peak = max(window)
    return window[-1] >= peak * 0.995


def compute_extension_metrics(bars: list[dict[str, Any]]) -> dict[str, Any] | None:
    if len(bars) < 55:
        return None
    closes = [b["c"] for b in bars]
    smas = sma_series(closes, 50)
    cur_close, cur_sma, prev_sma = closes[-1], smas[-1], smas[-6]
    atr_val = atr14(bars)
    if cur_sma is None or prev_sma is None or cur_sma <= 0 or atr_val is None:
        return None
    atr_dist = (cur_close - cur_sma) / atr_val
    pct_dist = ((cur_close - cur_sma) / cur_sma) * 100.0
    stretch_pct = _stretch_percentile_1y(closes, smas, pct_dist)
    return {
        "price": round(cur_close, 2),
        "sma50": round(cur_sma, 2),
        "sma50_rising": cur_sma > prev_sma,
        "atr14": round(atr_val, 4),
        "atr_from_sma50": round(atr_dist, 2),
        "pct_from_sma50": round(pct_dist, 2),
        "stretch_percentile_1y": stretch_pct,
        "spark_closes": [round(v, 2) for v in closes[-30:]],
        "spark_sma50": [round(v, 2) for v in smas[-30:] if v is not None],
    }


def _stretch_percentile_1y(
    closes: list[float], smas: list[float | None], current_pct: float
) -> int | None:
    samples = [
        ((c - s) / s) * 100.0
        for c, s in zip(closes[-252:], smas[-252:])
        if s is not None and s > 0
    ]
    if len(samples) < 20:
        return None
    below = sum(1 for x in samples if x <= current_pct)
    return int(round((below / len(samples)) * 100))


def check_stage2(bars: list[dict[str, Any]]) -> bool:
    closes = [b["c"] for b in bars]
    if len(closes) < 55:
        return False
    s50 = sma_series(closes, 50)
    if s50[-1] is None or s50[-6] is None or closes[-1] <= s50[-1] or s50[-1] <= s50[-6]:
        return False
    if len(closes) >= 200:
        s150, s200 = sma_series(closes, 150)[-1], sma_series(closes, 200)
        if s150 is not None and s200[-1] is not None and s200[-20] is not None:
            return s50[-1] > s150 and s50[-1] > s200[-1] and s200[-1] >= s200[-20] * 0.995
    return True


def detect_setup_tag(bars: list[dict[str, Any]], sma50: float, atr_val: float) -> str | None:
    if len(bars) < 25 or atr_val <= 0:
        return None
    recent_5 = bars[-5:]
    prev_15 = bars[-20:-5]
    # Check 50 SMA Undercut & Reclaim within last 4 bars
    undercut = any(b["l"] < sma50 for b in recent_5[:-1])
    if undercut and recent_5[-1]["c"] > sma50:
        return "50 SMA U&R reclaim"
    # Check volatility contraction + volume dry-up
    r5_range = sum((b["h"] - b["l"]) for b in recent_5) / 5.0
    p15_range = sum((b["h"] - b["l"]) for b in prev_15) / 15.0
    r5_vol = sum(b["v"] for b in recent_5) / 5.0
    p15_vol = sum(b["v"] for b in prev_15) / 15.0
    if p15_range > 0 and r5_range <= p15_range * 0.72:
        return "Tight base · dry-up" if (p15_vol > 0 and r5_vol <= p15_vol * 0.85) else "Tight base"
    if (bars[-1]["c"] - sma50) / atr_val >= 4.5:
        return "Vertical stretch"
    return "Orderly trend"


def avg_dollar_volume(bars: list[dict[str, Any]], period: int = 20) -> float:
    sample = bars[-period:]
    if not sample:
        return 0.0
    return sum(b["c"] * b["v"] for b in sample) / len(sample)


def classify_theme_alert(
    breadth_pct: float | None,
    group_atr50: float | None,
    weeks_leading: int,
    *,
    trim_min_atr: float,
    breadth_floor_pct: float,
) -> ThemeAlertState:
    if breadth_pct is not None and breadth_pct < breadth_floor_pct:
        return "exit"
    if group_atr50 is not None and group_atr50 < -0.5 and weeks_leading == 0:
        return "exit"
    if group_atr50 is not None and group_atr50 >= trim_min_atr:
        return "extended"
    return "normal"


def classify_stock_signal(
    *,
    theme_alert: ThemeAlertState,
    theme_rank: int | None,
    atr_from_sma50: float,
    sma50_rising: bool,
    stage2_pass: bool,
    is_held: bool,
    entry_max_atr: float,
    trim_min_atr: float,
) -> ActionSignal:
    if theme_alert == "exit" or atr_from_sma50 < DEFAULT_ENTRY_MIN_ATR or not stage2_pass:
        return "theme_exit" if (is_held or theme_alert == "exit") else "wait"
    if atr_from_sma50 >= trim_min_atr:
        return "trim_strength"
    in_top_theme = theme_rank is not None and theme_rank <= TOP_LEADER_RANK_CUTOFF
    if in_top_theme and sma50_rising and DEFAULT_ENTRY_MIN_ATR <= atr_from_sma50 <= entry_max_atr:
        return "entry_ready"
    return "hold" if is_held else "wait"


def build_equal_weight_basket(series_map: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Synthesize an equal-weighted daily OHLCV basket for custom themes without an ETF."""
    if not series_map:
        return []
    day_buckets: dict[str, list[dict[str, Any]]] = {}
    for bars in series_map.values():
        if not bars or bars[0]["c"] <= 0:
            continue
        base = bars[0]["c"]
        for bar in bars:
            scale = 100.0 / base
            day = bar_day(bar)
            day_buckets.setdefault(day, []).append({
                "t": bar["t"],
                "o": bar["o"] * scale,
                "h": bar["h"] * scale,
                "l": bar["l"] * scale,
                "c": bar["c"] * scale,
                "v": bar["v"],
            })
    result: list[dict[str, Any]] = []
    min_members = max(1, math.ceil(len(series_map) * 0.5))
    for day in sorted(day_buckets.keys()):
        items = day_buckets[day]
        if len(items) < min_members:
            continue
        n = len(items)
        result.append({
            "t": items[0]["t"],
            "o": sum(x["o"] for x in items) / n,
            "h": sum(x["h"] for x in items) / n,
            "l": sum(x["l"] for x in items) / n,
            "c": sum(x["c"] for x in items) / n,
            "v": sum(x["v"] for x in items),
        })
    return result


def compute_weekly_streaks(
    theme_bars: dict[str, list[dict[str, Any]]],
    spy_bars: list[dict[str, Any]],
    *,
    top_n: int = TOP_LEADER_RANK_CUTOFF,
) -> dict[str, tuple[int, int]]:
    """Return {theme_id: (consecutive_weeks_in_top_n, consecutive_weeks_above_sma50)}."""
    if not spy_bars or not theme_bars:
        return {}
    weekly_dates = _weekly_sample_dates(spy_bars)
    if not weekly_dates:
        return {tid: (0, 0) for tid in theme_bars}
    above_counts = {tid: _weeks_above_50(bars, weekly_dates) for tid, bars in theme_bars.items()}
    top_streak = _consecutive_top_weeks(theme_bars, spy_bars, weekly_dates, top_n)
    return {tid: (top_streak.get(tid, 0), above_counts.get(tid, 0)) for tid in theme_bars}


def _weekly_sample_dates(spy_bars: list[dict[str, Any]]) -> list[str]:
    by_iso_week: dict[tuple[int, int], str] = {}
    for bar in spy_bars:
        d = dt.datetime.fromtimestamp(bar["t"] / 1000, dt.timezone.utc).date()
        iso = d.isocalendar()
        by_iso_week[(iso.year, iso.week)] = d.isoformat()
    return [by_iso_week[k] for k in sorted(by_iso_week.keys())]


def _weeks_above_50(bars: list[dict[str, Any]], weekly_dates: list[str]) -> int:
    closes = [b["c"] for b in bars]
    smas = sma_series(closes, 50)
    by_day = {bar_day(b): (b["c"], smas[i]) for i, b in enumerate(bars)}
    streak = 0
    for day in reversed(weekly_dates):
        pair = by_day.get(day)
        if pair is None or pair[1] is None or pair[0] <= pair[1]:
            break
        streak += 1
    return streak


def _consecutive_top_weeks(
    theme_bars: dict[str, list[dict[str, Any]]],
    spy_bars: list[dict[str, Any]],
    weekly_dates: list[str],
    top_n: int,
) -> dict[str, int]:
    streaks = {tid: 0 for tid in theme_bars}
    active = set(theme_bars.keys())
    for day in reversed(weekly_dates):
        spy_slice = [b for b in spy_bars if bar_day(b) <= day]
        if len(spy_slice) < 25:
            break
        scores: dict[str, float] = {}
        above_50: dict[str, bool] = {}
        for tid, bars in theme_bars.items():
            sub = [b for b in bars if bar_day(b) <= day]
            _, gated = theme_rank_score(sub, spy_slice)
            if gated is not None:
                scores[tid] = gated
                smas = sma_series([b["c"] for b in sub], 50)
                above_50[tid] = bool(smas and smas[-1] is not None and sub[-1]["c"] > smas[-1])
        ranked = [tid for tid, _ in sorted(scores.items(), key=lambda x: x[1], reverse=True)][:top_n]
        winners = {tid for tid in ranked if above_50.get(tid, False)}
        for tid in list(active):
            if tid in winners:
                streaks[tid] += 1
            else:
                active.remove(tid)
        if not active:
            break
    return streaks
