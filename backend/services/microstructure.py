"""Time-of-day Relative Volume (RVOL) and live spread microstructure metrics."""
from __future__ import annotations

import asyncio
import math
from collections import OrderedDict
from datetime import datetime, timedelta, timezone

from domain.xnys_calendar import get_xnys_calendar

from services.plan_values import ET

_RVOL_BUCKET_SECONDS = 900
_MAX_RVOL_CACHE = 64
_rvol_cache: OrderedDict[tuple[str, int, int], dict] = OrderedDict()
_rvol_inflight: dict[tuple[str, int, int], asyncio.Task] = {}


def clear_microstructure_cache() -> None:
    """Clear bounded historical RVOL cache and in-flight coalescing state."""
    _rvol_cache.clear()
    _rvol_inflight.clear()


def _rvol_empty(today_vol: int | None = None) -> dict[str, float | int | str | None]:
    return {
        "rvol": None,
        "today_volume": today_vol,
        "avg_tod_volume": None,
        "rvol_as_of": None,
        "rvol_sessions": 0,
    }


def _completed_volumes(rows, now):
    by_day = {}
    for row in rows:
        stamp, volume = row.get("t"), row.get("v")
        if not isinstance(stamp, (float, int)) or not math.isfinite(stamp):
            continue
        if stamp % 900_000 or not 0 < stamp <= (now.timestamp() - 900) * 1000:
            continue
        if not isinstance(volume, (float, int)) or not math.isfinite(volume) or volume < 0:
            continue
        local = datetime.fromtimestamp(stamp / 1000, timezone.utc).astimezone(ET)
        by_day.setdefault(local.date(), {})[local.hour * 60 + local.minute] = volume
    return by_day


def _window_totals(by_day, now):
    calendar = get_xnys_calendar()
    today = now.astimezone(ET).date()
    if today not in by_day or not calendar.is_session(today):
        return []
    opening = calendar.session_open(today).to_pydatetime()
    cutoff = min(now, calendar.session_close(today).to_pydatetime())
    periods = int((cutoff - opening).total_seconds() // _RVOL_BUCKET_SECONDS)
    if periods < 1:
        return []
    minutes = range(570, 570 + 15 * periods, 15)
    totals = []
    for day in calendar.sessions_in_range(today - timedelta(days=45), today)[-21:]:
        volumes = by_day.get(day.date(), {})
        end = calendar.session_close(day).to_pydatetime().astimezone(ET)
        if end.hour * 60 + end.minute < minutes.stop or not all(m in volumes for m in minutes):
            continue
        totals.append((day.date(), sum(volumes[m] for m in minutes), end.replace(
            hour=minutes.stop // 60, minute=minutes.stop % 60)))
    return totals if totals and totals[-1][0] == today else []


def compute_tod_rvol(intraday_bars: list[dict], now: datetime) -> dict[str, float | int | str | None]:
    utc = now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
    totals = _window_totals(_completed_volumes(intraday_bars, utc), utc)
    if not totals:
        return _rvol_empty()
    _, today_vol, cutoff = totals[-1]
    prior = [total for _, total, _ in totals[:-1]]
    if not prior or sum(prior) <= 0:
        return _rvol_empty(int(today_vol))
    average = sum(prior) / len(prior)
    return {
        "rvol": round(today_vol / average, 2),
        "today_volume": int(today_vol),
        "avg_tod_volume": int(round(average)),
        "rvol_as_of": cutoff.isoformat(),
        "rvol_sessions": len(prior),
    }


def compute_spread_metrics(bid: float | None, ask: float | None) -> dict:
    """Compute live spread in cents, basis points, and plain-English liquidity verdict."""
    if bid is None or ask is None or not math.isfinite(bid) or not math.isfinite(ask) or bid <= 0 or ask <= bid:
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
    return {"spread_cents": cents, "spread_bps": bps, "verdict": verdict, "verdict_label": label}


def _cache_put(key: tuple[str, int, int], value: dict) -> None:
    _rvol_cache[key] = dict(value)
    _rvol_cache.move_to_end(key)
    while len(_rvol_cache) > _MAX_RVOL_CACHE:
        _rvol_cache.popitem(last=False)


def _connection_key(adapter) -> str:
    if adapter is None:
        return ""
    if hasattr(adapter, "is_connected") and not adapter.is_connected():
        return ""
    return str(getattr(adapter, "_connection_id", None) or "connected")


async def _load_rvol(adapter, data, key, now):
    cid, conid, _ = key
    try:
        history = await data.history_bars(conid, "21d", "15min")
        result = compute_tod_rvol(history.get("data", []), now)
        if cid != _connection_key(adapter):
            return _rvol_empty()
        if result["rvol_as_of"] is not None:
            _cache_put(key, result)
        return result
    except Exception:
        return _rvol_empty()
    finally:
        if _rvol_inflight.get(key) is asyncio.current_task():
            _rvol_inflight.pop(key, None)


async def _fetch_coalesced_rvol(adapter, data, conid: int, now: datetime) -> dict:
    cid = _connection_key(adapter)
    if data is None or not cid:
        return _rvol_empty()
    utc = now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
    key = cid, conid, int(utc.timestamp()) // _RVOL_BUCKET_SECONDS
    if key in _rvol_cache:
        _rvol_cache.move_to_end(key)
        return dict(_rvol_cache[key])
    task = _rvol_inflight.get(key)
    if task is None:
        task = asyncio.create_task(_load_rvol(adapter, data, key, utc))
        _rvol_inflight[key] = task
    return dict(await asyncio.shield(task))


def _read_best_bid_ask(adapter, conid: int) -> tuple[float | None, float | None]:
    pool = getattr(adapter, "_quote_pool", None)
    warm = pool.get_warm(conid) if pool is not None else None
    if not warm or warm.market_data_type != "live" or warm.freshness != "fresh":
        return None, None
    return warm.bid, warm.ask


async def build_microstructure_snapshot(adapter, data, conid: int, now: datetime) -> dict:
    """Assemble opt-in Level 2 / RVOL / spread microstructure snapshot."""
    session = _connection_key(adapter)
    rvol_info = await _fetch_coalesced_rvol(adapter, data, conid, now)
    bid, ask = _read_best_bid_ask(adapter, conid) if session and session == _connection_key(adapter) else (None, None)
    spread_info = compute_spread_metrics(bid, ask)
    return {"conid": conid, **rvol_info, **spread_info}
