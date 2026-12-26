"""Display-only candle subscriptions over the existing IB Gateway connection."""

import asyncio
from contextlib import aclosing
from datetime import datetime, timedelta, timezone

from domain.xnys_calendar import get_xnys_calendar

from exceptions import IBKRError
from models.chart_timeframe import ChartTimeframe
from services.ideas_chart import INTERVALS, _valid_bar
from services.plan_packaging import session_bounds
from services.plan_values import ET
from services.tws_data import BAR_SIZES

LIVE_CHART_TIMEFRAMES = frozenset({"1min", "5min", "15min", "30min", "1h", "4h", "1d"})


def _now():
    return datetime.now(timezone.utc)


def _status(state, *, retry_at=None):
    return {"type": "status", "state": state, "retryAt": retry_at}


def _market_closed(now):
    next_open = get_xnys_calendar().next_open(now)
    return _status("closed", retry_at=int(next_open.timestamp() * 1000))


def _bar_event(row, opens, closes, now, minutes, successor):
    stamp = datetime.fromtimestamp(row["t"] / 1000, timezone.utc)
    if not _valid_bar(row):
        return None
    if minutes:
        if not opens <= stamp < closes or stamp > now:
            return None
        elapsed = min(stamp + timedelta(minutes=minutes), closes) <= now
        complete = successor or elapsed
    else:
        if stamp.date() != opens.astimezone(ET).date():
            return None
        complete = now >= closes
    return {"type": "bar", "complete": complete,
            "candle": {"time": row["t"] // 1000, "open": row["o"], "high": row["h"],
                       "low": row["l"], "close": row["c"], "volume": row["v"]}}


def _batch_events(batch, bounds, now, minutes, seen):
    rows = sorted(batch, key=lambda row: row["t"])
    for index, row in enumerate(rows):
        event = _bar_event(row, *bounds, now, minutes, index < len(rows) - 1)
        if event is not None and seen.get(row["t"]) != event:
            seen[row["t"]] = event
            yield event


async def _session_updates(adapter, conid, timeframe, bounds, clock):
    minutes = INTERVALS[timeframe].minutes
    seen = {}
    last_batch = []
    stream = adapter.watch_chart_bars(conid, duration="3 D", bar_size=BAR_SIZES[timeframe])
    async with aclosing(stream) as updates:
        while (remaining := (bounds[1] - clock()).total_seconds()) > 0:
            try:
                batch = await asyncio.wait_for(anext(updates), remaining)
            except StopAsyncIteration:
                break
            except TimeoutError:
                if clock() < bounds[1]:
                    raise
                break
            last_batch = batch
            for event in _batch_events(batch, bounds, clock(), minutes, seen):
                yield event
    if clock() >= bounds[1]:
        for event in _batch_events(last_batch, bounds, bounds[1], minutes, seen):
            yield event


async def chart_updates(adapter, conid: int, timeframe: ChartTimeframe, *, clock=_now):
    identity = {"conid": conid, "timeframe": timeframe}
    now = clock()
    bounds = session_bounds(now)
    if not bounds or not bounds[0] <= now < bounds[1]:
        yield {**identity, **_market_closed(now)}
        return
    try:
        async with aclosing(_session_updates(adapter, conid, timeframe, bounds, clock)) as updates:
            async for event in updates:
                yield {**identity, **event}
    except (IBKRError, RuntimeError, TimeoutError, OSError):
        pass
    now = clock()
    status = _market_closed(now) if now >= bounds[1] else _status("unavailable")
    yield {**identity, **status}
