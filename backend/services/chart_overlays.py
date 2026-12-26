"""Chart session overlays (PDH/PDL/PDC, PMH/PML, Session VWAP, ATR14) & display-only extended hours."""
from __future__ import annotations

from datetime import datetime, timezone

from domain.xnys_calendar import get_xnys_calendar

from services.plan_values import ET


def compute_atr_14(daily_bars: list[dict]) -> float | None:
    """Wilder-style 14-day Average True Range (Normal daily swing) from completed daily bars."""
    if len(daily_bars) < 2:
        return None
    trs: list[float] = []
    for idx in range(1, len(daily_bars)):
        prev_c = float(daily_bars[idx - 1]["c"])
        high = float(daily_bars[idx]["h"])
        low = float(daily_bars[idx]["l"])
        trs.append(max(high - low, abs(high - prev_c), abs(low - prev_c)))
    if not trs:
        return None
    period = min(14, len(trs))
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = ((atr * (period - 1)) + tr) / period
    return round(atr, 4)


def compute_prior_day_levels(daily_bars: list[dict], now: datetime) -> dict[str, float | None]:
    """Return prior completed trading day's High, Low, Close (PDH/PDL/PDC)."""
    if not daily_bars:
        return {"pdh": None, "pdl": None, "pdc": None}
    today_et = now.astimezone(ET).date()
    prior = None
    for row in reversed(daily_bars):
        bar_date = datetime.fromtimestamp(row["t"] / 1000, timezone.utc).astimezone(ET).date()
        if bar_date < today_et:
            prior = row
            break
    if prior is None:
        prior = daily_bars[-1]
    return {
        "pdh": round(float(prior["h"]), 4),
        "pdl": round(float(prior["l"]), 4),
        "pdc": round(float(prior["c"]), 4),
    }


def compute_premarket_levels(intraday_bars: list[dict], now: datetime) -> dict[str, float | None]:
    """Return Premarket High/Low (PMH/PML, 04:00-09:30 ET) for the latest available session."""
    if not intraday_bars:
        return {"pmh": None, "pml": None}
    exchange = get_xnys_calendar()
    latest_day = datetime.fromtimestamp(intraday_bars[-1]["t"] / 1000, timezone.utc).astimezone(ET).date()
    if not exchange.is_session(latest_day):
        return {"pmh": None, "pml": None}
    rth_open = exchange.session_open(latest_day)
    pre_bars = []
    for row in intraday_bars:
        stamp = datetime.fromtimestamp(row["t"] / 1000, timezone.utc)
        if stamp.astimezone(ET).date() == latest_day and stamp < rth_open:
            pre_bars.append(row)
    if not pre_bars:
        return {"pmh": None, "pml": None}
    return {
        "pmh": round(max(float(b["h"]) for b in pre_bars), 4),
        "pml": round(min(float(b["l"]) for b in pre_bars), 4),
    }


def compute_session_vwap(intraday_bars: list[dict]) -> list[dict]:
    """Cumulative Session VWAP reset at each regular trading day (ET date)."""
    points: list[dict] = []
    current_day = None
    cum_pv = 0.0
    cum_vol = 0.0
    for row in intraday_bars:
        stamp = datetime.fromtimestamp(row["t"] / 1000, timezone.utc)
        day = stamp.astimezone(ET).date()
        if day != current_day:
            current_day = day
            cum_pv = 0.0
            cum_vol = 0.0
        vol = float(row.get("v") or 0.0)
        typical = (float(row["h"]) + float(row["l"]) + float(row["c"])) / 3.0
        cum_pv += typical * vol
        cum_vol += vol
        if cum_vol > 0:
            points.append({"time": int(row["t"] // 1000), "value": round(cum_pv / cum_vol, 4)})
    return points


def build_chart_overlays(
    *,
    daily_bars: list[dict],
    intraday_bars: list[dict],
    now: datetime,
    extended_hours_included: bool = False,
) -> dict:
    """Assemble full Track 3 chart overlay payload."""
    prior = compute_prior_day_levels(daily_bars, now)
    pre = compute_premarket_levels(intraday_bars, now)
    return {
        "atr_14": compute_atr_14(daily_bars),
        "pdh": prior["pdh"],
        "pdl": prior["pdl"],
        "pdc": prior["pdc"],
        "pmh": pre["pmh"],
        "pml": pre["pml"],
        "vwap": compute_session_vwap(intraday_bars),
        "extended_hours_included": extended_hours_included,
    }
