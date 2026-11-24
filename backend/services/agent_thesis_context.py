"""Obtain verifiable RTH market evidence; extended-hours data is out of scope."""
import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from exceptions import IBKRError
from services.plan_analysis import completed_bars, session_bars
from services.plan_packaging import session_bounds


async def read_thesis_context(reads, engine, symbol):
    conid, meta = await reads.stock(symbol)
    daily, intraday = await asyncio.gather(
        read_history(reads.data, conid, "3m", "1d"), read_history(reads.data, conid, "1d", "5min"),
    )
    quote = await reads.quote_for(conid, meta)
    now = engine.now()
    bounds = session_bounds(now)
    completed = completed_bars({"data": daily}, now)[-20:]
    intraday = session_bars({"data": intraday}, now)
    policy = await engine.settings()
    return {"conid": conid, "meta": meta, "quote": quote, "daily": completed,
            "opening": opening_bars(intraday, bounds, now), "bounds": bounds, "now": now, "policy": policy}


async def read_history(data, conid, period, bar):
    try:
        rows = (await data.history(conid, period, bar))["data"]
        return sorted((row for row in rows if all(k in row for k in ("t", "h", "l"))), key=lambda row: row["t"])
    except (IBKRError, TimeoutError):
        return []


def bar_time(row):
    return datetime.fromtimestamp(row["t"] / 1000, timezone.utc)


def opening_bars(rows, bounds, now):
    if not bounds:
        return []
    start, _ = bounds
    expected = {start + timedelta(minutes=5 * i) for i in range(3)}
    if now < max(expected) + timedelta(minutes=5):
        return []
    matches = {bar_time(row): row for row in rows if bar_time(row) in expected}
    return list(matches.values()) if set(matches) == expected else []


def market_summary(symbol, ctx):
    daily = ctx["daily"]
    move = sum((Decimal(str(r["h"])) - Decimal(str(r["l"])) for r in daily), Decimal(0))
    return {"symbol": symbol, "quote": ctx["quote"], "typical_move": f"{move / 20:.2f}" if len(daily) == 20 else None,
            "premarket_range": None, "max_risk": str(ctx["policy"].max_risk),
            "daily_loss_limit": str(ctx["policy"].daily_loss_limit)}
