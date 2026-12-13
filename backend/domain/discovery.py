"""Pure market-truth calculations for discovery liquidity, aligned sectors, and hygiene filters."""
from __future__ import annotations

import math
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Sequence

from models.discovery import FilterDecision, FilterMetrics
from models.market_scanner import ScannerHygieneFilters


def _valid_positive(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) and num > 0 else None


def _valid_nonneg(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) and num >= 0 else None


def average_dollar_volume(bars: Sequence[dict[str, Any]], *, window: int = 20) -> Decimal | None:
    """Mean of close * share volume over the exact preceding `window` completed sessions."""
    if window <= 0 or len(bars) < window:
        return None
    sample = bars[-window:]
    dates = [row.get("date") for row in sample]
    if any(dates) and (not all(dates) or dates != sorted(set(dates))):
        return None
    total = Decimal("0")
    for bar in sample:
        close = _valid_positive(bar.get("c"))
        volume = _valid_nonneg(bar.get("v"))
        if close is None or volume is None:
            return None
        total += Decimal(str(close)) * Decimal(str(volume))
    return (total / Decimal(window)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def aligned_common_sessions(
    etf_bars: Sequence[dict[str, Any]],
    spy_bars: Sequence[dict[str, Any]],
) -> tuple[list[str], dict[str, float], dict[str, float]]:
    """Return sorted common completed session dates where both ETF and SPY have valid positive closes."""
    etf_map = {
        str(b["date"]): c
        for b in etf_bars
        if b.get("date") and (c := _valid_positive(b.get("c"))) is not None
    }
    spy_map = {
        str(b["date"]): c
        for b in spy_bars
        if b.get("date") and (c := _valid_positive(b.get("c"))) is not None
    }
    # Preserve the benchmark window even when a component is missing its latest bar.
    common = sorted({str(b["date"]) for b in spy_bars if b.get("date")})
    for index, day in enumerate(reversed(common)):
        if day not in etf_map or day not in spy_map:
            common = common[len(common) - index:]
            break
    return common, etf_map, spy_map


def aligned_sector_strength(
    etf_bars: Sequence[dict[str, Any]],
    spy_bars: Sequence[dict[str, Any]],
    sessions: int,
) -> float | None:
    """100 * [(ETF close today / ETF close t-N) - (SPY close today / SPY close t-N)] in pp."""
    if sessions <= 0:
        return None
    common, etf_map, spy_map = aligned_common_sessions(etf_bars, spy_bars)
    if len(common) <= sessions:
        return None
    end_date = common[-1]
    start_date = common[-1 - sessions]
    etf_ratio = etf_map[end_date] / etf_map[start_date]
    spy_ratio = spy_map[end_date] / spy_map[start_date]
    return round(100.0 * (etf_ratio - spy_ratio), 2)


def aligned_return_pct(
    bars: Sequence[dict[str, Any]],
    common_dates: Sequence[str],
    sessions: int,
) -> float | None:
    """Simple return in percent over `sessions` aligned dates."""
    if sessions <= 0 or len(common_dates) <= sessions:
        return None
    close_map = {
        str(b["date"]): c
        for b in bars
        if b.get("date") and (c := _valid_positive(b.get("c"))) is not None
    }
    end_c = close_map.get(common_dates[-1])
    start_c = close_map.get(common_dates[-1 - sessions])
    if end_c is None or start_c is None:
        return None
    return round(((end_c / start_c) - 1.0) * 100.0, 2)


def session_range_pct(high: float | None, low: float | None, last: float | None) -> float | None:
    """100 * (high - low) / last when all inputs are finite, last > 0, and high >= low >= 0."""
    hi = _valid_nonneg(high)
    lo = _valid_nonneg(low)
    px = _valid_positive(last)
    if hi is None or lo is None or px is None or hi < lo:
        return None
    return round(((hi - lo) / px) * 100.0, 2)


def filter_eligibility(metrics: FilterMetrics, filters: ScannerHygieneFilters) -> FilterDecision:
    """Strict broker-slice filter eligibility: unknown required metrics never pass as verified."""
    failed: list[str] = []
    if metrics.last_price is not None and metrics.last_price < filters.min_price:
        failed.append("price_below_min")
    if (
        metrics.avg_dollar_volume_20d is not None
        and float(metrics.avg_dollar_volume_20d) < filters.min_avg_dollar_volume
    ):
        failed.append("adv_below_min")
    if metrics.range_pct is not None and metrics.range_pct < filters.min_daily_swing_pct:
        failed.append("range_below_min")
    if (
        filters.max_daily_swing_pct is not None
        and metrics.range_pct is not None
        and metrics.range_pct > filters.max_daily_swing_pct
    ):
        failed.append("range_above_max")
    if failed:
        return FilterDecision(state="filtered", reasons=failed)

    missing: list[str] = []
    if metrics.last_price is None:
        missing.append("missing_price")
    if filters.min_avg_dollar_volume > 0 and metrics.avg_dollar_volume_20d is None:
        missing.append("missing_adv_20d")
    if (
        (filters.min_daily_swing_pct > 0 or filters.max_daily_swing_pct is not None)
        and metrics.range_pct is None
    ):
        missing.append("missing_range_pct")
    if missing:
        return FilterDecision(state="missing", reasons=missing)
    return FilterDecision(state="verified", reasons=[])
