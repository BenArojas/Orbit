"""Time-of-day Relative Volume (RVOL) and live spread microstructure metrics."""
from __future__ import annotations

from datetime import datetime, timezone

from services.plan_values import ET


def compute_tod_rvol(intraday_bars: list[dict], now: datetime) -> dict[str, float | int | None]:
    """Compare today's cumulative volume to the average cumulative volume at the same ET time."""
    if not intraday_bars:
        return {"rvol": None, "today_volume": None, "avg_tod_volume": None}
    by_day: dict = {}
    for row in intraday_bars:
        stamp = datetime.fromtimestamp(row["t"] / 1000, timezone.utc).astimezone(ET)
        by_day.setdefault(stamp.date(), []).append((stamp.hour * 60 + stamp.minute, float(row.get("v") or 0.0)))
    days = sorted(by_day.keys())
    if len(days) < 2:
        return {"rvol": None, "today_volume": None, "avg_tod_volume": None}
    latest_day = days[-1]
    latest_entries = by_day[latest_day]
    cutoff_min = max(minute for minute, _ in latest_entries)
    today_vol = sum(vol for _, vol in latest_entries)

    prior_totals: list[float] = []
    for day in days[:-1][-20:]:
        vol_at_tod = sum(vol for minute, vol in by_day[day] if minute <= cutoff_min)
        if vol_at_tod > 0:
            prior_totals.append(vol_at_tod)
    if not prior_totals:
        return {"rvol": None, "today_volume": int(today_vol), "avg_tod_volume": None}
    avg_tod = sum(prior_totals) / len(prior_totals)
    rvol = round(today_vol / avg_tod, 2) if avg_tod > 0 else None
    return {
        "rvol": rvol,
        "today_volume": int(today_vol),
        "avg_tod_volume": int(round(avg_tod)),
    }


def compute_spread_metrics(bid: float | None, ask: float | None) -> dict:
    """Compute live spread in cents, basis points, and plain-English liquidity verdict."""
    if bid is None or ask is None or bid <= 0 or ask <= 0 or ask < bid:
        return {
            "spread_cents": None,
            "spread_bps": None,
            "verdict": "unavailable",
            "verdict_label": "Quote spread unavailable",
        }
    spread = ask - bid
    mid = (ask + bid) / 2.0
    cents = round(spread * 100, 2)
    bps = round((spread / mid) * 10_000, 1) if mid > 0 else 0.0
    if bps <= 5.0:
        verdict, label = "tight", "Tight & liquid"
    elif bps <= 20.0:
        verdict, label = "normal", "Normal spread"
    else:
        verdict, label = "wide", "Wide spread — use limit orders"
    return {
        "spread_cents": cents,
        "spread_bps": bps,
        "verdict": verdict,
        "verdict_label": label,
    }


async def build_microstructure_snapshot(adapter, data, conid: int, now: datetime) -> dict:
    """Assemble opt-in Level 2 / RVOL / spread microstructure snapshot."""
    bid = ask = None
    try:
        quote = await adapter.get_quote(conid)
        bid, ask = quote.bid, quote.ask
    except Exception:
        pass
    bars: list[dict] = []
    if data is not None:
        try:
            history = await data.history_bars(conid, "21d", "15min")
            bars = history.get("data", []) if isinstance(history, dict) else []
        except Exception:
            bars = []
    rvol_info = compute_tod_rvol(bars, now)
    spread_info = compute_spread_metrics(bid, ask)
    return {"conid": conid, **rvol_info, **spread_info}
