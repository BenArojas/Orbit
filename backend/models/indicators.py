"""Indicator and Fibonacci request and response contracts."""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field
from constants.ibkr_history import Timeframe
from models import CandleData

class IndicatorRequest(BaseModel):
    """
    Request to compute one or more technical indicators for a stock.

    The frontend sends this when showing a chart or running the screener.
    Example: "Compute RSI and MACD for AAPL on the 1D timeframe"

    conid:     IBKR's unique ID for the stock
    timeframe: Frontend timeframe string — the router maps this to a
               canonical (period, bar) pair via TIMEFRAME_SPEC.
               Valid values: "1m", "5m", "15m", "30m", "1h", "4h", "1D", "1W", "1M"
    indicators: Which indicators to compute — use their short names:
               "rsi", "macd", "ema_9", "ema_21", "ema_50", "ema_200",
               "bbands", "vwap", "atr", "stoch", "obv", "adx",
               "volume", "fibonacci"

    Deprecated:
    period:    Legacy period string ("3M", "1Y", etc.). Kept for backwards
               compatibility — new callers must use `timeframe` instead.
               Ignored when `timeframe` is provided.
    """
    conid: int
    timeframe: Literal["1m", "5m", "15m", "30m", "1h", "4h", "1D", "1W", "1M"] = "1D"
    indicators: list[str] = Field(
        default=["rsi", "macd", "ema_50", "ema_200"],
        description="List of indicator names to compute",
    )
    # Deprecated — kept for backwards compat, remove in next release
    period: Optional[str] = None
    # Optional override for the IBKR history fetch window.
    # When set, overrides the period from TIMEFRAME_SPEC while keeping the bar size.
    # Accepts the same labels as the frontend 'defaultPeriod' setting:
    # '1M', '3M', '6M', '1Y', '2Y', '5Y'.
    history_period: Optional[str] = None


class IndicatorValue(BaseModel):
    """
    A single data point for an indicator at a specific time.

    For simple indicators (RSI, EMA, ATR, OBV, ADX), only 'value' is set.
    For complex indicators, extra fields are used:
      - MACD: value=MACD line, signal=signal line, histogram=histogram
      - Bollinger Bands: value=middle, upper=upper band, lower=lower band
      - Stochastic: value=K line, signal=D line
    """
    time: int                                    # Unix timestamp (seconds)
    value: Optional[float] = None                # Main indicator value
    signal: Optional[float] = None               # Signal/secondary line (MACD, Stochastic)
    histogram: Optional[float] = None            # MACD histogram bar
    upper: Optional[float] = None                # Upper band (Bollinger)
    lower: Optional[float] = None                # Lower band (Bollinger)


class IndicatorResult(BaseModel):
    """
    Computed values for one indicator.

    name:    Which indicator this is (e.g., "rsi")
    type:    How to display it: "overlay" (on the chart), "oscillator" (below),
             "histogram" (as bars), "value" (just a number), "line" (separate line)
    values:  The computed data points
    params:  The parameters used (e.g., {"period": 14} for RSI)
    """
    name: str
    type: str                                    # "overlay", "oscillator", "histogram", "value", "line"
    values: list[IndicatorValue]
    params: dict[str, float | int | str] = {}    # Parameters used for computation


class FibonacciLevel(BaseModel):
    """
    A single Fibonacci level (retracement OR extension).

    Levels are horizontal lines on a chart at specific percentages of a
    swing range. Traders watch them for reactions (bounces, rejections,
    breakouts).

    Retracement levels used in Parallax: 0, 0.382, 0.5, 0.618, 0.65, 0.716, 1.0.
    The 0.618 / 0.65 / 0.716 band is the "golden pocket" — the primary
    reaction zone for most setups. 0.236 and 0.786 are intentionally NOT
    rendered — they are not part of Ofek's methodology.

    Extension levels: 1.272, 1.414, 1.5, 1.618, 1.786, 2, 2.618, 3, 3.618, 4, 4.618.
    """
    level: float              # Ratio (e.g., 0.618, 1.618)
    price: float              # Actual price at this level
    label: str                # Display label (e.g., "0.618", "Golden Pocket")
    kind: str                 # "retracement" or "extension"
    golden_pocket: bool = False  # True for 0.618 / 0.65 / 0.716


class FibonacciCandidate(BaseModel):
    """
    A swing candidate the algorithm considered.

    The top-scoring candidate becomes the active fib; lower-scoring
    candidates are returned for transparency so the user can see what else
    was in play.

    `status` indicates whether the swing is currently tradeable:
      - "active"     — current price is still inside the swing's wick
                       range. Eligible to become the primary fib.
      - "played_out" — a post-swing wick has crossed the target boundary
                       (above swing_high for up, below swing_low for down).
                       Useful historical context, not an entry candidate.
      - "broken"     — a post-swing wick has crossed the invalidation
                       boundary (below swing_low for up, above swing_high
                       for down). The swing is invalidated.
    """
    swing_high: float
    swing_low: float
    swing_high_time: int
    swing_low_time: int
    direction: str                # "up" or "down"
    score: float                  # 0-100 composite confidence
    swing_clarity: float          # 0-1 — clean V-shape vs choppy
    multi_touch_count: int        # touches of golden pocket levels after swing
    rejection_intensity: float    # 0-1 — max reaction strength at fib levels
    stretched_penalty: float      # 0-1 — 0=far from price (penalized), 1=close
    recency: float                # 0-1 — 1=most recent, 0=oldest
    is_nested: bool = False       # True if entirely inside a higher-scoring candidate
    parent_index: Optional[int] = None  # Index of parent candidate if nested
    status: Literal["active", "played_out", "broken"] = "active"


class FibonacciResult(BaseModel):
    """
    Fibonacci analysis for one timeframe.

    The service auto-detects the highest-scoring swing, computes BOTH
    retracement and extension levels from it, and reports every candidate
    swing it considered along with the full scoring breakdown. The frontend
    renders the active fib on the chart.

    This result is fib-only — it does NOT reach into EMAs, watchlists, or
    other indicators. Cross-indicator confluence and watchlist framing are
    outside this fib-only result.
    """
    tool_mode: str = "retracement"  # "retracement" or "extension" (which is primary)
    swing_high: float
    swing_low: float
    swing_high_time: int            # Unix timestamp (seconds)
    swing_low_time: int             # Unix timestamp (seconds)
    direction: str                  # "up" (low→high) or "down" (high→low)
    levels: list[FibonacciLevel]         # Retracement levels
    extensions: list[FibonacciLevel]     # Extension levels
    score: float                    # 0-100 confidence of the active swing
    swing_clarity: float            # 0-1
    timeframe_clarity: str          # "clean" or "choppy"
    candidates: list[FibonacciCandidate]  # All considered swings (sorted by score desc)
    convergence_zones: list[dict] = []    # Cross-TF fib-to-fib convergences (populated post-hoc)
    is_nested: bool = False         # Active fib is nested inside a larger parent
    parent_fib_id: Optional[str] = None   # Future hook for locked-parent linking
    reasoning: str                  # Human-readable explanation for the user
    source: str = "auto"            # "auto", "manual", or "locked"

    # When no candidate is currently inside the swing's wick range,
    # `no_active_fib` is True. In that state the swing/levels fields carry
    # placeholder values (typically copied from the highest-scored historical
    # candidate) and MUST NOT be rendered as an authoritative fib on the
    # chart. The Candidates panel still gets populated so the user can pick
    # a historical swing to study.
    no_active_fib: bool = False
    no_active_fib_reason: Optional[str] = None


class IndicatorComputeResponse(BaseModel):
    """
    Full response from POST /indicators/compute.

    Contains all the indicators the frontend requested, plus Fibonacci
    levels if requested. Also echoes back the candle data so the frontend
    has everything it needs in one response.
    """
    conid: int
    timeframe: str                                     # Echoed from request for cache verification
    period: str                                        # Deprecated — kept for backwards compat
    candles: list[CandleData]                          # The raw price data used
    indicators: list[IndicatorResult]                  # Computed indicator values
    fibonacci: Optional[FibonacciResult] = None        # Fibonacci levels (if requested)


# ═══════════════════════════════════════════════════════════════
#  Fibonacci Config — user-editable scoring weights (Branch 3)
# ═══════════════════════════════════════════════════════════════
#
# The Fibonacci scoring algorithm combines five weighted factors. v1
# shipped with hardcoded defaults. Branch 3 makes the weights
# user-editable so traders can emphasize the factors that matter most
# for their style. Weights are stored in the existing `settings` table
# under key="fib_weights" as a JSON blob — no new table is needed.
#
# A future v2 learning algorithm (`PROJECT_PLAN.md`) will adjust
# these weights automatically based on subsequent price action. Until
# then they are purely user-controlled.


class FibConfig(BaseModel):
    """
    Full Fibonacci tool configuration exposed to the frontend.

    The frontend fetches this once on app mount (cached with
    staleTime: Infinity) and uses it for: rendering glossary tooltips,
    plugging weights into the score-breakdown explainer, and computing
    candidate-override level prices on the client without a round-trip.
    """
    ratios: list[float]              # Retracement ratios: [0, 0.382, 0.5, 0.618, 0.65, 0.716, 1.0]
    extension_ratios: list[float]    # Extension ratios: [1.272 ... 4.618]
    weights: dict[str, float]        # Factor name → weight. Sum is normalized to 1.0.


class UpdateFibConfigRequest(BaseModel):
    """
    PUT /fibonacci/config body — currently only the weights are
    user-editable. Ratios are fixed (Ofek's methodology) and not exposed
    to user editing.

    Validation happens server-side (in the router/db layer):
      - Each weight must be 0 ≤ w ≤ 1.
      - Sum must be within [0.95, 1.05] and is normalized to exactly 1.0.
      - Factor names must match the canonical set.
    Violations raise InvalidFibWeightsError → HTTP 400.
    """
    weights: dict[str, float]


# ═══════════════════════════════════════════════════════════════
#  Fibonacci Locked Drawings (Phase 4 — task 4.4)
# ═══════════════════════════════════════════════════════════════


class LockFibonacciRequest(BaseModel):
    """
    Lock a fib drawing so it persists across app restarts and shows on
    ALL timeframes (per Ofek's spec: "locked fibs show on all TFs").
    """
    conid: int
    timeframe: str                    # Timeframe this fib was drawn on
    tool_type: str = "retracement"    # "retracement" or "extension"
    swing_high_price: float
    swing_high_time: int
    swing_low_price: float
    swing_low_time: int
    direction: str                    # "up" or "down"
    user_note: Optional[str] = None   # Optional annotation


class LockedFibonacciResponse(BaseModel):
    """A locked fib drawing as returned from the DB."""
    id: int
    conid: int
    timeframe: str
    tool_type: str
    swing_high_price: float
    swing_high_time: int
    swing_low_price: float
    swing_low_time: int
    direction: str
    user_note: Optional[str] = None
    locked_at: str


# ═══════════════════════════════════════════════════════════════
#  Sectors (Phase 3 — tasks 3.3, 3.4)
# ═══════════════════════════════════════════════════════════════
