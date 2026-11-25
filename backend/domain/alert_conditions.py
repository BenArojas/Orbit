"""Alert predicates and indicator values."""
import logging
from typing import Any
from models import CandleData

log = logging.getLogger("parallax.scanner")
_NEWS_CANDLE_LOOKBACK = 20

def _passes(op: str, actual: float, thr: float | None, prev: float | None) -> bool:
    """Per-condition predicate. Module-level so tests can call it directly."""
    if thr is None:
        return bool(actual)
    if op == "above":
        return actual > thr
    if op == "below":
        return actual < thr
    if op == "crosses_above":
        return prev is not None and prev <= thr and actual > thr
    if op == "crosses_below":
        return prev is not None and prev >= thr and actual < thr
    if op == "fires":
        return actual >= thr
    return False


def _scalar_pair(
    indicator: str,
    result: Any,
    last_close: float,
    last_volume: float,
    candles: list[CandleData],
) -> tuple[float | None, float | None]:
    """
    Return (current, previous) scalar values for one indicator, applying
    the per-indicator semantics documented in the module docstring.

    `result` is the IndicatorResult from IndicatorService or None when the
    indicator failed to compute.
    """
    if indicator == "volume":
        prev = float(candles[-2].volume) if len(candles) >= 2 else None
        return last_volume, prev

    if result is None or not getattr(result, "values", None):
        return None, None

    vals = result.values

    def _scalar(entry: Any) -> float | None:
        if entry is None:
            return None

        if indicator == "macd":
            return entry.histogram if entry.histogram is not None else entry.value

        if indicator == "stoch":
            return entry.value

        if indicator.startswith("ema_"):
            if entry.value is None:
                return None
            return last_close - entry.value

        if indicator == "vwap":
            if entry.value is None:
                return None
            return last_close - entry.value

        if indicator == "bbands":
            upper = entry.upper
            lower = entry.lower
            if upper is None or lower is None:
                return None
            band_width = upper - lower
            if band_width == 0:
                return None
            return (last_close - lower) / band_width

        # Default: rsi, atr, adx, obv
        return entry.value

    curr = _scalar(vals[-1])
    prev = _scalar(vals[-2]) if len(vals) >= 2 else None
    return curr, prev


def _evaluate_news_candle_metric(
    method: str | None,
    candles: list[CandleData],
) -> float | None:
    """
    Compute the news-candle metric for the last bar using a 20-bar lookback.

    Methods:
      - volume_spike: last.volume / avg(prev 20 volumes)     (multiplier)
      - range_spike:  (high-low) / avg(prev 20 ranges)       (multiplier)
      - gap:          |open - prev.close| / prev.close * 100 (percentage)
      - long_wick:    max(upper_wick, lower_wick) / body     (ratio)

    Returns the metric value or None if it can't be computed. The caller
    feeds this into the bar dict as `bar["news_candle"]` and `_passes`
    compares it against the rule threshold using "above"/"fires".
    """
    if not method or len(candles) < 2:
        return None

    last = candles[-1]

    if method == "volume_spike":
        if len(candles) < _NEWS_CANDLE_LOOKBACK + 1:
            return None
        window = candles[-_NEWS_CANDLE_LOOKBACK - 1:-1]
        avg_vol = sum(c.volume for c in window) / len(window)
        if avg_vol <= 0:
            return None
        return float(last.volume) / avg_vol

    if method == "range_spike":
        if len(candles) < _NEWS_CANDLE_LOOKBACK + 1:
            return None
        window = candles[-_NEWS_CANDLE_LOOKBACK - 1:-1]
        avg_range = sum((c.high - c.low) for c in window) / len(window)
        if avg_range <= 0:
            return None
        return float(last.high - last.low) / avg_range

    if method == "gap":
        prev = candles[-2]
        if prev.close == 0:
            return None
        return abs(last.open - prev.close) / prev.close * 100.0

    if method == "long_wick":
        body = abs(last.close - last.open)
        if body == 0:
            return None
        upper_wick = last.high - max(last.open, last.close)
        lower_wick = min(last.open, last.close) - last.low
        return max(upper_wick, lower_wick) / body

    log.warning("Scanner: unknown news_candle_method '%s'", method)
    return None
