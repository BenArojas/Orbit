"""Vectorized Fibonacci auto-swing detection and scoring engine."""

from __future__ import annotations

import heapq
import logging
from dataclasses import dataclass

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from models import (
    CandleData,
    FibonacciCandidate,
    FibonacciLevel,
    FibonacciResult,
)

log = logging.getLogger("parallax.indicators")

FIB_RETRACEMENT_LEVELS: list[float] = [0.0, 0.382, 0.5, 0.618, 0.65, 0.716, 1.0]
FIB_EXTENSION_LEVELS: list[float] = [
    1.272, 1.414, 1.5, 1.618, 1.786, 2.0, 2.618, 3.0, 3.618, 4.0, 4.618,
]
GOLDEN_POCKET_LEVELS: set[float] = {0.618, 0.65, 0.716}
PIVOT_WINDOW = 5
MAX_CANDIDATES = 6

LEVEL_IMPORTANCE: dict[float, float] = {
    0.382: 0.50,
    0.5: 0.85,
    0.618: 1.00,
    0.65: 1.00,
    0.716: 1.00,
}
LEVEL_TOLERANCE = 0.02
LEVEL_DECAY = 0.18

DEFAULT_FIB_WEIGHTS: dict[str, float] = {
    "swing_clarity": 0.25,
    "recency": 0.35,
    "multi_touch": 0.10,
    "rejection_intensity": 0.15,
    "stretched_penalty": 0.15,
}

_GP_BOT_RATIO = 0.618
_GP_TOP_RATIO = 0.716


@dataclass(frozen=True)
class _FibSeries:
    highs: np.ndarray
    lows: np.ndarray
    closes: np.ndarray
    times: np.ndarray
    range_cumsum: np.ndarray
    global_avg_range: float
    suffix_max_high: np.ndarray
    suffix_min_low: np.ndarray
    fwd3_max: np.ndarray
    fwd3_min: np.ndarray


def _build_series(
    highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, times: np.ndarray
) -> _FibSeries:
    n = len(highs)
    bar_ranges = highs - lows
    range_cumsum = np.empty(n + 1, dtype=np.float64)
    range_cumsum[0] = 0.0
    np.cumsum(bar_ranges, out=range_cumsum[1:])
    suffix_max_high = np.maximum.accumulate(highs[::-1])[::-1]
    suffix_min_low = np.minimum.accumulate(lows[::-1])[::-1]
    fwd3_max, fwd3_min = _precompute_fwd3(closes)
    return _FibSeries(
        highs=highs,
        lows=lows,
        closes=closes,
        times=times,
        range_cumsum=range_cumsum,
        global_avg_range=float(bar_ranges.mean()) if n else 0.0,
        suffix_max_high=suffix_max_high,
        suffix_min_low=suffix_min_low,
        fwd3_max=fwd3_max,
        fwd3_min=fwd3_min,
    )


def _precompute_fwd3(closes: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    n = len(closes)
    if n <= 2:
        empty = np.empty(0, dtype=np.float64)
        return empty, empty
    c1 = closes[1 : n - 1]
    c2 = closes[2:n]
    fwd_max = np.maximum(c1, c2)
    fwd_min = np.minimum(c1, c2)
    if n >= 4:
        fwd_max[:-1] = np.maximum(fwd_max[:-1], closes[3:n])
        fwd_min[:-1] = np.minimum(fwd_min[:-1], closes[3:n])
    return fwd_max, fwd_min


def find_pivots(
    highs: np.ndarray, lows: np.ndarray, window: int = PIVOT_WINDOW
) -> tuple[list[int], list[int]]:
    """Vectorized strict fractal pivot detection within +-window bars."""
    n = len(highs)
    if n <= window * 2:
        return [], []
    span = window * 2 + 1
    hi_win = sliding_window_view(highs, span)
    lo_win = sliding_window_view(lows, span)
    hi_center = highs[window : n - window]
    lo_center = lows[window : n - window]
    is_hi = (hi_center == hi_win.max(axis=1)) & ((hi_win == hi_center[:, None]).sum(axis=1) == 1)
    is_lo = (lo_center == lo_win.min(axis=1)) & ((lo_win == lo_center[:, None]).sum(axis=1) == 1)
    return (np.flatnonzero(is_hi) + window).tolist(), (np.flatnonzero(is_lo) + window).tolist()


def _candidate_pairs(
    pivot_lows: list[int], pivot_highs: list[int], highs: np.ndarray, lows: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    lo_grid, hi_grid = np.meshgrid(
        np.asarray(pivot_lows, dtype=np.int64),
        np.asarray(pivot_highs, dtype=np.int64),
        indexing="ij",
    )
    lo_arr = lo_grid.ravel()
    hi_arr = hi_grid.ravel()
    valid = (hi_arr != lo_arr) & ((highs[hi_arr] - lows[lo_arr]) > 0.0)
    lo_arr = lo_arr[valid]
    hi_arr = hi_arr[valid]
    is_up = hi_arr > lo_arr
    orig_idx = np.arange(len(lo_arr), dtype=np.int64)
    return lo_arr, hi_arr, is_up, orig_idx


def _compute_base_factors(
    s: _FibSeries,
    lo_arr: np.ndarray,
    hi_arr: np.ndarray,
    is_up: np.ndarray,
    current_price: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    n = len(s.highs)
    swing_high = s.highs[hi_arr]
    swing_low = s.lows[lo_arr]
    price_range = swing_high - swing_low
    later_idx = np.maximum(lo_arr, hi_arr)
    post_len = (n - 1) - later_idx

    post_avg = np.where(
        post_len >= 5,
        (s.range_cumsum[n] - s.range_cumsum[later_idx + 1]) / np.maximum(post_len, 1),
        s.global_avg_range,
    )
    clarity = np.where(post_avg > 0.0, np.minimum(1.0, (price_range / post_avg) / 15.0), 0.5)
    recency = later_idx / max(1, n - 1)

    anchor = np.where(is_up, swing_high, swing_low)
    sign = np.where(is_up, 1.0, -1.0)
    stretched = np.zeros(len(lo_arr), dtype=np.float64)
    for ratio, imp in LEVEL_IMPORTANCE.items():
        lp = anchor - sign * price_range * ratio
        rel_dist = np.abs(current_price - lp) / price_range
        prox = np.where(
            rel_dist <= LEVEL_TOLERANCE,
            1.0,
            np.maximum(0.0, 1.0 - (rel_dist - LEVEL_TOLERANCE) / LEVEL_DECAY),
        )
        np.maximum(stretched, prox * imp, out=stretched)
    return clarity, recency, stretched, later_idx


def _touch_and_rejection(
    s: _FibSeries,
    later_idx: int,
    swing_low: float,
    swing_high: float,
    is_up: bool,
) -> tuple[int, float]:
    start = later_idx + 1
    post_len = len(s.highs) - start
    if post_len <= 0:
        return 0, 0.0
    price_range = swing_high - swing_low
    if is_up:
        gp_high = swing_high - price_range * _GP_BOT_RATIO
        gp_low = swing_high - price_range * _GP_TOP_RATIO
    else:
        gp_low = swing_low + price_range * _GP_BOT_RATIO
        gp_high = swing_low + price_range * _GP_TOP_RATIO
    if gp_low > gp_high:
        gp_low, gp_high = gp_high, gp_low

    post_highs = s.highs[start:]
    post_lows = s.lows[start:]
    in_zone = (post_highs >= gp_low) & (post_lows <= gp_high)
    if not in_zone.any():
        return 0, 0.0
    touches = int(in_zone[0]) + (int(np.count_nonzero(in_zone[1:] & ~in_zone[:-1])) if post_len > 1 else 0)
    if post_len <= 2:
        return touches, 0.0
    touch_mask = in_zone[:-2]
    if not touch_mask.any():
        return touches, 0.0
    closes_slice = s.closes[start : len(s.highs) - 2][touch_mask]
    if is_up:
        moves = s.fwd3_max[start:][touch_mask] - closes_slice
    else:
        moves = closes_slice - s.fwd3_min[start:][touch_mask]
    max_move = float(moves.max())
    rejection = max(0.0, min(1.0, (max_move / price_range) * 4.0))
    return touches, rejection


def _swing_status(s: _FibSeries, later_idx: int, swing_low: float, swing_high: float, is_up: bool) -> str:
    start = later_idx + 1
    if start < len(s.highs):
        max_hi = float(s.suffix_max_high[start])
        min_lo = float(s.suffix_min_low[start])
    else:
        max_hi = float(s.highs[-1])
        min_lo = float(s.lows[-1])
    if is_up:
        if max_hi > swing_high:
            return "played_out"
        if min_lo < swing_low:
            return "broken"
        return "active"
    if min_lo < swing_low:
        return "played_out"
    if max_hi > swing_high:
        return "broken"
    return "active"


def _make_candidate(
    s: _FibSeries,
    lo_i: int,
    hi_i: int,
    later_i: int,
    up: bool,
    score: float,
    clarity: float,
    touches: int,
    rej: float,
    stretched: float,
    recency: float,
) -> FibonacciCandidate:
    sw_lo, sw_hi = float(s.lows[lo_i]), float(s.highs[hi_i])
    return FibonacciCandidate(
        swing_high=round(sw_hi, 4), swing_low=round(sw_lo, 4),
        swing_high_time=int(s.times[hi_i]), swing_low_time=int(s.times[lo_i]),
        direction="up" if up else "down", score=score,
        swing_clarity=round(clarity, 3), multi_touch_count=touches,
        rejection_intensity=round(rej, 3), stretched_penalty=round(stretched, 3),
        recency=round(recency, 3),
        status=_swing_status(s, later_i, sw_lo, sw_hi, up),
    )


def _select_top_candidates(
    s: _FibSeries,
    lo_arr: np.ndarray,
    hi_arr: np.ndarray,
    is_up: np.ndarray,
    orig_idx: np.ndarray,
    current_price: float,
    weights: dict[str, float],
) -> list[FibonacciCandidate]:
    clarity, recency, stretched, later_arr = _compute_base_factors(s, lo_arr, hi_arr, is_up, current_price)
    base = weights["swing_clarity"] * clarity + weights["recency"] * recency + weights["stretched_penalty"] * stretched
    max_extra = max(0.0, weights["multi_touch"]) + max(0.0, weights["rejection_intensity"])
    upper_pts = (base + max_extra) * 100.0
    heap: list[tuple[float, int, FibonacciCandidate]] = []

    for pos in np.lexsort((orig_idx, -upper_pts)):
        if len(heap) == MAX_CANDIDATES and upper_pts[pos] < heap[0][0] - 0.06:
            break
        lo_i, hi_i, later_i = int(lo_arr[pos]), int(hi_arr[pos]), int(later_arr[pos])
        up = bool(is_up[pos])
        touches, rej = _touch_and_rejection(s, later_i, float(s.lows[lo_i]), float(s.highs[hi_i]), up)
        score = round((float(base[pos]) + weights["multi_touch"] * min(1.0, touches / 3.0) + weights["rejection_intensity"] * rej) * 100.0, 1)
        o_idx = int(orig_idx[pos])
        if len(heap) == MAX_CANDIDATES and (score, -o_idx) <= (heap[0][0], heap[0][1]):
            continue
        cand = _make_candidate(s, lo_i, hi_i, later_i, up, score, float(clarity[pos]), touches, rej, float(stretched[pos]), float(recency[pos]))
        item = (score, -o_idx, cand)
        heapq.heappush(heap, item) if len(heap) < MAX_CANDIDATES else heapq.heapreplace(heap, item)

    heap.sort(key=lambda t: (-t[0], -t[1]))
    return [t[2] for t in heap]


def _mark_nesting(scored: list[FibonacciCandidate]) -> None:
    for i, child in enumerate(scored):
        child_lo, child_hi = min(child.swing_low, child.swing_high), max(child.swing_low, child.swing_high)
        child_t0, child_t1 = min(child.swing_low_time, child.swing_high_time), max(child.swing_low_time, child.swing_high_time)
        for j in range(i):
            parent = scored[j]
            if (
                child_lo >= min(parent.swing_low, parent.swing_high)
                and child_hi <= max(parent.swing_low, parent.swing_high)
                and child_t0 >= min(parent.swing_low_time, parent.swing_high_time)
                and child_t1 <= max(parent.swing_low_time, parent.swing_high_time)
            ):
                child.is_nested = True
                child.parent_index = j
                break


def build_fib_levels(
    swing_low: float, swing_high: float, direction: str, ratios: list[float], kind: str
) -> list[FibonacciLevel]:
    """Compute retracement or extension FibonacciLevel entries for a swing."""
    price_range = swing_high - swing_low
    levels: list[FibonacciLevel] = []
    for ratio in ratios:
        if kind == "retracement":
            price = swing_high - price_range * ratio if direction == "up" else swing_low + price_range * ratio
        else:
            price = swing_high + price_range * (ratio - 1.0) if direction == "up" else swing_low - price_range * (ratio - 1.0)
        is_gp = ratio in GOLDEN_POCKET_LEVELS
        if ratio == 0.0:
            label = "0"
        elif ratio == 1.0:
            label = "1.0"
        elif is_gp:
            label = f"{ratio:g} (GP)"
        else:
            label = f"{ratio:g}"
        levels.append(FibonacciLevel(level=ratio, price=round(price, 4), label=label, kind=kind, golden_pocket=is_gp))
    return levels


def build_fib_reasoning(
    top: FibonacciCandidate, all_candidates: list[FibonacciCandidate], tf_clarity: str
) -> str:
    """Human-readable explanation of why the winning swing was chosen."""
    parts = [
        f"Active fib: {top.direction} swing from ${top.swing_low:.2f} → ${top.swing_high:.2f} "
        f"(score {top.score:.1f}/100, status={top.status}).",
        f"Factors — clarity={top.swing_clarity:.2f}, multi_touch={top.multi_touch_count}, "
        f"rejection={top.rejection_intensity:.2f}, stretched={top.stretched_penalty:.2f}, "
        f"recency={top.recency:.2f}.",
        f"Timeframe clarity: {tf_clarity}.",
    ]
    if len(all_candidates) > 1:
        non_active = sum(1 for c in all_candidates if c.status != "active")
        second_best = next((c for c in all_candidates[1:] if c.status == "active"), None)
        if second_best is not None:
            parts.append(f"Considered {len(all_candidates)} candidates; second-best active scored {second_best.score:.1f}.")
        else:
            parts.append(f"Considered {len(all_candidates)} candidates; only one was alive (others played out or broken).")
        if non_active:
            parts.append(f"{non_active} candidate(s) discarded as played_out/broken.")
    if top.is_nested:
        parts.append("This candidate is nested inside a higher-scoring parent fib.")
    return " ".join(parts)


def _assemble_result(
    scored: list[FibonacciCandidate], tool_mode: str
) -> FibonacciResult:
    active = [c for c in scored if c.status == "active"]
    if not active:
        log.info("No active fib candidates (all played out or broken) — returning no_active_fib=True with %d historical candidates", len(scored))
        ph = scored[0]
        return FibonacciResult(
            tool_mode=tool_mode, swing_high=ph.swing_high, swing_low=ph.swing_low,
            swing_high_time=ph.swing_high_time, swing_low_time=ph.swing_low_time,
            direction=ph.direction,
            levels=build_fib_levels(ph.swing_low, ph.swing_high, ph.direction, FIB_RETRACEMENT_LEVELS, "retracement"),
            extensions=build_fib_levels(ph.swing_low, ph.swing_high, ph.direction, FIB_EXTENSION_LEVELS, "extension"),
            score=ph.score, swing_clarity=ph.swing_clarity, timeframe_clarity="choppy",
            candidates=scored, convergence_zones=[], is_nested=ph.is_nested, parent_fib_id=None,
            reasoning="No entry-quality fib on this timeframe — current price is outside every detected swing range. The Candidates panel still lists the highest-scored historical swings for context.",
            source="auto", no_active_fib=True,
            no_active_fib_reason="No swing has price currently inside its wick range.",
        )
    top = active[0]
    tf_clarity = "clean" if len(active) < 2 or (top.score - active[1].score) >= 15.0 else "choppy"
    return FibonacciResult(
        tool_mode=tool_mode, swing_high=top.swing_high, swing_low=top.swing_low,
        swing_high_time=top.swing_high_time, swing_low_time=top.swing_low_time,
        direction=top.direction,
        levels=build_fib_levels(top.swing_low, top.swing_high, top.direction, FIB_RETRACEMENT_LEVELS, "retracement"),
        extensions=build_fib_levels(top.swing_low, top.swing_high, top.direction, FIB_EXTENSION_LEVELS, "extension"),
        score=top.score, swing_clarity=top.swing_clarity, timeframe_clarity=tf_clarity,
        candidates=scored, convergence_zones=[], is_nested=top.is_nested, parent_fib_id=None,
        reasoning=build_fib_reasoning(top, scored, tf_clarity),
        source="auto", no_active_fib=False, no_active_fib_reason=None,
    )


def compute_fibonacci_from_arrays(
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    times: np.ndarray,
    *,
    tool_mode: str = "retracement",
    weights: dict[str, float] | None = None,
) -> FibonacciResult | None:
    """Auto-detect and score the best Fibonacci swing from OHLCV NumPy arrays."""
    active_weights = weights if weights is not None else DEFAULT_FIB_WEIGHTS
    n = len(highs)
    if n < (PIVOT_WINDOW * 2 + 5):
        log.warning("Not enough data for Fibonacci analysis (%d candles, need %d)", n, PIVOT_WINDOW * 2 + 5)
        return None
    pivot_highs, pivot_lows = find_pivots(highs, lows, window=PIVOT_WINDOW)
    if not pivot_highs or not pivot_lows:
        log.info("No fractal pivots found — falling back to global extremes")
        pivot_highs = [int(highs.argmax())]
        pivot_lows = [int(lows.argmin())]
    lo_arr, hi_arr, is_up, orig_idx = _candidate_pairs(pivot_lows, pivot_highs, highs, lows)
    if len(lo_arr) == 0:
        return None
    series = _build_series(highs, lows, closes, times)
    scored = _select_top_candidates(series, lo_arr, hi_arr, is_up, orig_idx, float(closes[-1]), active_weights)
    if not scored:
        return None
    _mark_nesting(scored)
    return _assemble_result(scored, tool_mode)


def compute_fibonacci_from_candles(
    candles: list[CandleData],
    *,
    tool_mode: str = "retracement",
    weights: dict[str, float] | None = None,
) -> FibonacciResult | None:
    """Compute Fibonacci analysis directly from CandleData without building a Pandas DataFrame."""
    highs = np.fromiter((c.high for c in candles), dtype=np.float64, count=len(candles))
    lows = np.fromiter((c.low for c in candles), dtype=np.float64, count=len(candles))
    closes = np.fromiter((c.close for c in candles), dtype=np.float64, count=len(candles))
    times = np.fromiter((c.time for c in candles), dtype=np.int64, count=len(candles))
    return compute_fibonacci_from_arrays(highs, lows, closes, times, tool_mode=tool_mode, weights=weights)
