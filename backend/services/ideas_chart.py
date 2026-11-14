"""Chart series from completed TWS bars; no frontend indicator arithmetic."""
import asyncio
from datetime import datetime, timedelta, timezone

import exchange_calendars as xcals

from exceptions import IBKRError
from services.indicators import IndicatorService
from services.plan_analysis import completed_bars, indicator_evidence, session_bars


async def history_or_empty(data, conid, period, bar):
    try:
        return await data.history(conid, period, bar)
    except IBKRError as exc:
        return {"data": [], "coverage": {"ath_status": "unknown", "reason": str(exc)}}


async def chart_evidence(data, conid, timeframe):
    now = datetime.now(timezone.utc)
    daily_history, weekly_history = await asyncio.gather(
        history_or_empty(data, conid, "3y", "1d"), history_or_empty(data, conid, "3y", "1w"))
    daily, weekly = completed_bars(daily_history, now), completed_bars(weekly_history, now, weekly=True)
    intraday = []
    if timeframe == "5min":
        intraday = session_bars(await history_or_empty(data, conid, "2d", "5min"), now)
    bars = weekly if timeframe == "1w" else intraday if timeframe == "5min" else daily
    indicators = indicator_evidence(daily, weekly, intraday)
    series = {}
    closes = [b["c"] for b in bars]
    for name, period, ema in (("ema_21", 21, True), ("sma_50", 50, False), ("sma_200", 200, False)):
        needed = period * 3 if ema else period
        values = IndicatorService.ema_series(closes, period) if ema else []
        points = []
        for i in range(needed - 1, len(bars)):
            value = values[i - period + 1] if ema else sum(closes[i-period+1:i+1]) / period
            points.append({"time": bars[i]["t"] // 1000, "value": value})
        series[name] = {"points": points, "needs_bars": needed, "has_bars": len(bars),
                        "unit": "weeks" if timeframe == "1w" else "5-minute bars" if timeframe == "5min" else "days"}
    exchange = xcals.get_calendar("XNYS")
    for period in (8, 9):
        values = IndicatorService.ema_series([b["c"] for b in weekly], period)
        closed = []
        for i in range(3 * period - 1, len(weekly)):
            day = datetime.fromisoformat(weekly[i]["date"]).date()
            start = day - timedelta(days=day.weekday())
            end = exchange.sessions_in_range(start, start + timedelta(days=6))[-1].date().isoformat()
            closed.append((end, values[i - period + 1]))
        points, cursor = [], -1
        for b in bars:
            day = datetime.fromtimestamp(b["t"] / 1000, timezone.utc).date().isoformat()
            while cursor + 1 < len(closed) and closed[cursor + 1][0] <= day:
                cursor += 1
            if timeframe == "1w":
                i = weekly.index(b)
                if i >= 3 * period - 1:
                    points.append({"time": b["t"] // 1000, "value": values[i - period + 1]})
            elif cursor >= 0:
                points.append({"time": b["t"] // 1000, "value": closed[cursor][1]})
        series[f"weekly_ema_{period}"] = {"points": points, "needs_bars": 3 * period,
                                           "has_bars": len(weekly), "unit": "completed weeks"}
    return {"conid": conid, "source": "tws", "timeframe": timeframe, "completed_bars_only": True,
            "candles": [{"time": b["t"] // 1000, "open": b["o"], "high": b["h"],
                         "low": b["l"], "close": b["c"], "volume": b["v"]} for b in bars],
            "series": series, "indicators": indicators, "coverage": daily_history.get("coverage", {}),
            "issues": [h["coverage"]["reason"] for h in (daily_history, weekly_history)
                       if not h.get("data") and h.get("coverage", {}).get("reason")]}
