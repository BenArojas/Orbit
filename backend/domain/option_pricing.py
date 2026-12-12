"""Pure Black-Scholes valuation, expected-move, and liquidity math for options."""
from __future__ import annotations

import math
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from typing import Literal

LiquidityStatus = Literal["liquid", "wide_spread", "thin", "unavailable"]

DEFAULT_RISK_FREE_RATE = 0.045
DEFAULT_ANNUAL_VOL = 0.20


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def black_scholes_price(
    spot: float,
    strike: float,
    dte_days: float,
    iv: float,
    right: Literal["C", "P"],
    rate: float = DEFAULT_RISK_FREE_RATE,
) -> float:
    """Closed-form Black-Scholes European option price."""
    if spot <= 0 or strike <= 0:
        return 0.0
    intrinsic = max(0.0, spot - strike) if right == "C" else max(0.0, strike - spot)
    if dte_days <= 0 or iv <= 0:
        return intrinsic
    t = max(dte_days / 365.0, 1e-6)
    sqrt_t = math.sqrt(t)
    sigma_sqrt_t = iv * sqrt_t
    if sigma_sqrt_t <= 1e-9:
        return intrinsic
    d1 = (math.log(spot / strike) + (rate + 0.5 * iv * iv) * t) / sigma_sqrt_t
    d2 = d1 - sigma_sqrt_t
    disc = math.exp(-rate * t)
    if right == "C":
        return max(intrinsic, spot * _norm_cdf(d1) - strike * disc * _norm_cdf(d2))
    return max(intrinsic, strike * disc * _norm_cdf(-d2) - spot * _norm_cdf(-d1))


def ceil_option_tick(value: float, tick: float) -> float:
    price, increment = Decimal(str(value)), Decimal(str(tick))
    return float((price / increment).to_integral_value(rounding=ROUND_CEILING) * increment)


def estimate_single_leg_at_target(
    *,
    spot: float,
    target_spot: float,
    strike: float,
    dte_days: float,
    right: Literal["C", "P"],
    current_price: float,
    iv: float | None = None,
    delta: float | None = None,
    gamma: float | None = None,
) -> float:
    """Estimate single-leg option price when underlying reaches target_spot."""
    if iv is not None and iv > 0 and spot > 0 and strike > 0:
        now_bs = black_scholes_price(spot, strike, dte_days, iv, right)
        tgt_bs = black_scholes_price(target_spot, strike, max(dte_days * 0.65, 0.25), iv, right)
        return max(0.0, current_price + (tgt_bs - now_bs))
    if delta is not None:
        move = target_spot - spot
        g = gamma or 0.0
        return max(0.0, current_price + delta * move + 0.5 * g * move * move)
    fallback_iv = DEFAULT_ANNUAL_VOL
    now_bs = black_scholes_price(spot, strike, max(dte_days, 1.0), fallback_iv, right)
    tgt_bs = black_scholes_price(target_spot, strike, max(dte_days * 0.65, 0.25), fallback_iv, right)
    return max(0.0, current_price + (tgt_bs - now_bs))


def estimate_vertical_spread_at_target(
    *,
    spot: float,
    target_spot: float,
    long_strike: float,
    short_strike: float,
    dte_days: float,
    right: Literal["C", "P"],
    current_debit: float,
    iv: float | None = None,
) -> float:
    """Estimate vertical debit spread value at target_spot, capped at spread width."""
    width = abs(short_strike - long_strike)
    sigma = iv if (iv is not None and iv > 0) else DEFAULT_ANNUAL_VOL
    now_long = black_scholes_price(spot, long_strike, max(dte_days, 0.5), sigma, right)
    now_short = black_scholes_price(spot, short_strike, max(dte_days, 0.5), sigma, right)
    tgt_long = black_scholes_price(target_spot, long_strike, max(dte_days * 0.65, 0.25), sigma, right)
    tgt_short = black_scholes_price(target_spot, short_strike, max(dte_days * 0.65, 0.25), sigma, right)
    delta_val = (tgt_long - tgt_short) - (now_long - now_short)
    return max(0.0, min(width, current_debit + delta_val))


def expected_move(
    spot: float | None,
    dte_days: float,
    iv: float | None = None,
    atr_14: float | None = None,
) -> float | None:
    """Compute expected 1-sigma underlying move over dte_days using IV or ATR-14 fallback."""
    if spot is None or spot <= 0:
        return None
    horizon_days = max(dte_days, 1.0)
    if iv is not None and iv > 0:
        return round(spot * iv * math.sqrt(horizon_days / 252.0), 2)
    if atr_14 is not None and atr_14 > 0:
        return round(atr_14 * math.sqrt(horizon_days), 2)
    return round(spot * DEFAULT_ANNUAL_VOL * math.sqrt(horizon_days / 252.0), 2)


def classify_liquidity(
    bid: float | None,
    ask: float | None,
    volume: float | None = None,
) -> tuple[LiquidityStatus, str | None]:
    """Classify option quote liquidity and return a plain-English warning if needed."""
    if bid is None or ask is None or ask <= 0 or bid < 0 or ask < bid:
        return "unavailable", "Live bid/ask quote unavailable."
    mid = (bid + ask) / 2.0
    spread = ask - bid
    spread_pct = (spread / mid) if mid > 0 else 1.0
    if spread_pct > 0.12 and spread > 0.15:
        return "wide_spread", f"Wide bid/ask spread (${spread:.2f}, {spread_pct * 100:.0f}% of mid). Use limit orders."
    if volume is not None and volume < 20:
        return "thin", f"Low daily volume ({int(volume)} contracts). Expect slower fills."
    return "liquid", None


def vertical_spread_metrics(
    *,
    long_strike: Decimal,
    short_strike: Decimal,
    net_debit: Decimal,
    right: Literal["C", "P"],
    risk_budget: Decimal,
) -> dict[str, Decimal | int]:
    """Deterministic Python sizing and payoff bounds for a long vertical debit spread."""
    width = abs(short_strike - long_strike)
    if net_debit <= 0 or net_debit >= width:
        raise ValueError("Net debit must be positive and strictly less than the spread width")
    unit_risk = net_debit * Decimal(100)
    contracts = int(risk_budget // unit_risk)
    max_loss = unit_risk * contracts
    max_profit = (width - net_debit) * Decimal(100) * contracts
    breakeven = (long_strike + net_debit) if right == "C" else (long_strike - net_debit)
    return {
        "contracts": contracts,
        "unit_risk": unit_risk,
        "max_loss": max_loss,
        "max_profit": max_profit,
        "spread_width": width,
        "breakeven": breakeven,
    }


def round_tick(value: float, tick: float = 0.05) -> Decimal:
    """Round a float price to the nearest valid option tick size."""
    step = Decimal(str(tick if tick > 0 else 0.05))
    raw = Decimal(str(max(value, float(step))))
    steps = (raw / step).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return max(step, steps * step)
