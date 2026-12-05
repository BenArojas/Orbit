"""Chart series from completed TWS bars; no frontend indicator arithmetic."""
import asyncio
import math
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

import exchange_calendars as xcals

from exceptions import IBKRError, SymbolNotFoundError
from models.chart_timeframe import ChartTimeframe
from models.strength_compare import ComparisonSnapshot, StrengthCandle, StrengthSeries, StrengthSession
from services.indicators import IndicatorService
from services.plan_analysis import completed_bars, indicator_evidence
from services.plan_values import ET

AVERAGES = (("ema_9", 9, True), ("ema_21", 21, True), ("sma_50", 50, False), ("sma_200", 200, False))


@dataclass(frozen=True)
class ChartInterval:
    period: str
    unit: str
    minutes: int = 0
    sessions: int = 0


INTERVALS: dict[ChartTimeframe, ChartInterval] = {
    "1min": ChartInterval("5d", "1-minute bars", 1, 1),
    "5min": ChartInterval("7d", "5-minute bars", 5, 1),
    "15min": ChartInterval("21d", "15-minute bars", 15, 5),
    "30min": ChartInterval("35d", "30-minute bars", 30, 10),
    "1h": ChartInterval("60d", "hourly bars", 60, 15),
    "4h": ChartInterval("180d", "4-hour bars", 240, 30),
    "1d": ChartInterval("3y", "days"),
    "1w": ChartInterval("5y", "weeks"),
    "1m": ChartInterval("20y", "months"),
}


async def history_or_empty(data, conid, period, bar, *, include_earliest=True):
    try:
        if not include_earliest and hasattr(data, "history_bars"):
            return await data.history_bars(conid, period, bar)
        return await data.history(conid, period, bar)
    except IBKRError as exc:
        return {"data": [], "coverage": {"ath_status": "unknown", "reason": str(exc)}}


def _valid_bar(row):
    prices = [row.get(key) for key in ("o", "h", "l", "c")]
    volume = row.get("v")
    return (
        all(isinstance(value, (int, float)) and math.isfinite(value) for value in (*prices, volume))
        and min(prices) > 0 and volume >= 0 and row["h"] == max(prices) and row["l"] == min(prices)
    )


def _intraday_bars(history, now, minutes):
    exchange = xcals.get_calendar("XNYS")
    sessions = {}
    for row in history.get("data", []):
        stamp = datetime.fromtimestamp(row["t"] / 1000, timezone.utc)
        day = stamp.astimezone(ET).date()
        sessions.setdefault(day, {})[stamp] = {**row, "date": day}
    return [
        bar for day, rows in sorted(sessions.items()) if exchange.is_session(day)
        for bar in _completed_session(rows, exchange.session_open(day), exchange.session_close(day), now, minutes)
    ]


def _completed_session(rows, opens, closes, now, minutes):
    stamps = sorted(stamp for stamp in rows if opens <= stamp < closes and stamp <= now)
    bars = []
    for index, start in enumerate(stamps):
        end = min(start + timedelta(minutes=minutes), closes)
        if index + 1 < len(stamps):
            end = min(end, stamps[index + 1])
        if end <= now and _valid_bar(rows[start]):
            bars.append(rows[start])
    return bars


def _monthly_bars(history, now):
    exchange = xcals.get_calendar("XNYS")
    current = now.astimezone(ET).date().replace(day=1)
    last = date(current.year, current.month, monthrange(current.year, current.month)[1])
    sessions = exchange.sessions_in_range(current, last)
    current_complete = len(sessions) > 0 and exchange.session_close(sessions[-1]) <= now

    months = {}
    for row in sorted(history.get("data", []), key=lambda bar: bar["t"]):
        stamp = datetime.fromtimestamp(row["t"] / 1000, timezone.utc).date()
        month = stamp.replace(day=1)
        if (month < current or (month == current and current_complete)) and _valid_bar(row):
            months[month] = row
    return list(months.values())


def _visible_intraday(bars, now, sessions):
    if sessions == 1:
        return [bar for bar in bars if bar["date"] == now.astimezone(ET).date()]
    dates = list(dict.fromkeys(bar["date"] for bar in bars))
    included = set(dates[-sessions:])
    return [bar for bar in bars if bar["date"] in included]


def _average_points(bars, closes, visible_from, period, exponential):
    needed = period * 3 if exponential else period
    values = IndicatorService.ema_series(closes, period) if exponential else []
    points = []
    for index in range(max(needed - 1, visible_from), len(bars)):
        value = (values[index - period + 1] if exponential
                 else sum(closes[index - period + 1:index + 1]) / period)
        points.append({"time": bars[index]["t"] // 1000, "value": value})
    return {"points": points, "needs_bars": needed, "has_bars": len(bars)}


def _chart_series(bars, visible, timeframe):
    closes = [row["c"] for row in bars]
    visible_from = len(bars) - len(visible)
    return {
        name: {**_average_points(bars, closes, visible_from, period, exponential), "unit": INTERVALS[timeframe].unit}
        for name, period, exponential in AVERAGES
    }


def _requested_bars(timeframe, history, daily, weekly, now):
    if timeframe == "1d":
        return daily, daily
    if timeframe == "1w":
        return weekly, weekly
    if timeframe == "1m":
        monthly = _monthly_bars(history, now)
        return monthly, monthly
    interval = INTERVALS[timeframe]
    bars = _intraday_bars(history, now, interval.minutes)
    return bars, _visible_intraday(bars, now, interval.sessions)


def _extended_intraday_bars(history, now, minutes):
    """Display-only completed intraday bars including premarket/after-hours (orders remain RTH-only)."""
    rows = sorted(history.get("data", []), key=lambda r: r["t"])
    bars = []
    for idx, row in enumerate(rows):
        start = datetime.fromtimestamp(row["t"] / 1000, timezone.utc)
        end = start + timedelta(minutes=minutes)
        if idx + 1 < len(rows):
            nxt = datetime.fromtimestamp(rows[idx + 1]["t"] / 1000, timezone.utc)
            end = min(end, nxt)
        if end <= now and _valid_bar(row):
            bars.append(row)
    return bars


async def chart_evidence(data, conid, timeframe: ChartTimeframe, *, include_extended: bool = False):
    from services.chart_overlays import build_chart_overlays
    now = datetime.now(timezone.utc)
    interval = INTERVALS[timeframe]
    weekly_period = interval.period if timeframe == "1w" else "3y"
    requests = [history_or_empty(data, conid, INTERVALS["1d"].period, "1d"),
                history_or_empty(data, conid, weekly_period, "1w")]
    if timeframe not in ("1d", "1w"):
        requests.append(history_or_empty(data, conid, interval.period, timeframe))
    daily_history, weekly_history, *extra_history = await asyncio.gather(*requests)
    daily = completed_bars(daily_history, now)
    weekly = completed_bars(weekly_history, now, weekly=True)
    history = extra_history[0] if extra_history else weekly_history if timeframe == "1w" else daily_history
    if include_extended and interval.minutes:
        bars = _extended_intraday_bars(history, now, interval.minutes)
        visible = bars[-1500:]
    else:
        bars, visible = _requested_bars(timeframe, history, daily, weekly, now)
    intraday_for_overlays = history.get("data", []) if interval.minutes else []
    rth_count = len(_intraday_bars(history, now, interval.minutes)) if (include_extended and interval.minutes) else len(bars)
    overlays = build_chart_overlays(
        daily_bars=daily,
        intraday_bars=intraday_for_overlays,
        now=now,
        extended_hours_included=bool(include_extended and interval.minutes and len(bars) > rth_count),
    )
    return {
        "conid": conid, "source": "tws", "timeframe": timeframe, "completed_bars_only": True,
        "candles": [{"time": bar["t"] // 1000, "open": bar["o"], "high": bar["h"],
                     "low": bar["l"], "close": bar["c"], "volume": bar["v"]} for bar in visible],
        "series": _chart_series(bars, visible, timeframe),
        "indicators": indicator_evidence(daily, weekly, visible if timeframe == "5min" else ()),
        "overlays": overlays,
        "coverage": daily_history.get("coverage", {}),
        "issues": [history["coverage"]["reason"] for history in (daily_history, weekly_history, *extra_history)
                   if not history.get("data") and history.get("coverage", {}).get("reason")],
    }


def _strength_session(now) -> StrengthSession:
    calendar = xcals.get_calendar("XNYS")
    day = now.astimezone(ET).date()
    session = calendar.date_to_session(day, direction="previous")
    opens = calendar.session_open(session)
    if opens > now:
        session = calendar.previous_session(session)
        opens = calendar.session_open(session)
    closes = calendar.session_close(session)
    return {"date": session.date().isoformat(), "open": int(opens.timestamp()),
            "close": int(closes.timestamp()), "is_open": opens <= now < closes}


async def _strength_benchmark(data, symbol):
    if not symbol:
        return None
    try:
        return await data.get_conid(symbol, sec_type="STK")
    except (IBKRError, SymbolNotFoundError):
        return None


async def _strength_metadata(data, conid):
    try:
        return await data.contract_info(conid)
    except (IBKRError, SymbolNotFoundError):
        return {}


def _strength_candle(row, timeframe) -> StrengthCandle:
    stamp = datetime.fromtimestamp(row["t"] / 1000, timezone.utc)
    if timeframe == "1w":
        stamp = stamp - timedelta(days=stamp.weekday())
    return {"time": int(stamp.timestamp()), "open": row["o"], "high": row["h"],
            "low": row["l"], "close": row["c"], "volume": row["v"]}


def _strength_candles(history, timeframe, now, session):
    if session:
        lower, upper = session["open"] * 1000, session["close"] * 1000
        rows = [row for row in history.get("data", []) if lower <= row["t"] < upper]
        bars = _intraday_bars({"data": rows}, now, INTERVALS[timeframe].minutes)
    elif timeframe == "1m":
        bars = _monthly_bars(history, now)
    else:
        bars = completed_bars(history, now, weekly=timeframe == "1w")
    candles = (_strength_candle(row, timeframe) for row in bars[-390 if session else -120:])
    by_time = {candle["time"]: candle for candle in candles}
    return [by_time[time] for time in sorted(by_time)]


def _strength_series(conid, symbol, histories, timeframe, now, session) -> StrengthSeries:
    if conid is None:
        issue = f"{symbol} could not be resolved." if symbol else "No verified sector benchmark."
        return {"conid": None, "symbol": symbol, "candles": [], "issue": issue}
    candles = _strength_candles(histories[conid], timeframe, now, session)
    issue = None if candles else histories[conid].get("coverage", {}).get("reason") or "No completed bars for this window."
    return {"conid": conid, "symbol": symbol, "candles": candles, "issue": issue}


async def comparison_snapshot(data, conid: int, timeframe: ChartTimeframe, *,
                              now: datetime) -> ComparisonSnapshot:
    interval = INTERVALS[timeframe]
    session = _strength_session(now) if interval.minutes else None
    metadata, market = await asyncio.gather(_strength_metadata(data, conid), _strength_benchmark(data, "SPY"))
    sector_symbol = metadata.get("sector_etf")
    sector = await _strength_benchmark(data, sector_symbol)
    instruments = {"stock": (conid, metadata.get("symbol")), "market": (market, "SPY"),
                   "sector": (sector, sector_symbol)}
    ids = sorted({cid for cid, _ in instruments.values() if cid is not None})
    period = "5d" if session else interval.period
    raw = await asyncio.gather(*(history_or_empty(data, cid, period, timeframe, include_earliest=False) for cid in ids))
    histories = dict(zip(ids, raw))
    return {
        "timeframe": timeframe, "session": session,
        "stock": _strength_series(*instruments["stock"], histories, timeframe, now, session),
        "market": _strength_series(*instruments["market"], histories, timeframe, now, session),
        "sector": _strength_series(*instruments["sector"], histories, timeframe, now, session),
    }
