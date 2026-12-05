"""Live price, relative-strength, and tick reads for the Phase 6 Live cockpit."""
from __future__ import annotations

from exceptions import IBKRError
from services.plan_analysis import compare, completed_bars
from services.plan_values import number
from services.tws_history_cache import completed_session_key

_VS_SPY_CACHE: dict[tuple[int, str], float | None] = {}


async def live_price(adapter, connected_fn, conid, metadata=None):
    if not connected_fn():
        return None, "unknown"
    try:
        quote = await adapter.get_quote(conid, contract_info=metadata)
    except (IBKRError, RuntimeError, TimeoutError):
        return None, "unknown"
    for value in (quote.last, quote.bid, quote.ask, quote.close):
        if value is not None:
            try:
                px = number(value)
                if px > 0:
                    return px, quote.market_data_type
            except ValueError:
                pass
    return None, quote.market_data_type


async def load_spy_completed_bars(engine, data, connected_fn):
    if data is None or not connected_fn():
        return None, None
    try:
        now = engine.now()
        spy_id = await data.get_conid("SPY", sec_type="STK")
        fetch_bars = getattr(data, "history_bars", data.history)
        spy_bars = completed_bars(await fetch_bars(spy_id, "1y", "1d"), now)
        return spy_id, spy_bars
    except (IBKRError, RuntimeError, TimeoutError, ValueError, KeyError):
        return None, None


async def vs_spy_3m(engine, data, connected_fn, conid, *, spy_id=None, spy_bars=None):
    if data is None or not connected_fn():
        return None
    now = engine.now()
    skey = completed_session_key(now)
    cache_key = (conid, skey)
    if cache_key in _VS_SPY_CACHE:
        return _VS_SPY_CACHE[cache_key]
    try:
        if spy_id is None or spy_bars is None:
            spy_id, spy_bars = await load_spy_completed_bars(engine, data, connected_fn)
        if spy_id is None or not spy_bars:
            return None
        if spy_id == conid:
            _VS_SPY_CACHE[cache_key] = 0.0
            return 0.0
        fetch_bars = getattr(data, "history_bars", data.history)
        stock_bars = completed_bars(await fetch_bars(conid, "1y", "1d"), now)
        common = {b["date"] for b in stock_bars} & {b["date"] for b in spy_bars}
        aligned_stock = [b for b in stock_bars if b["date"] in common]
        aligned_spy = [b for b in spy_bars if b["date"] in common]
        res = compare(aligned_stock, aligned_spy)
        period = res["periods"].get("3M", {})
        if period.get("status") == "available":
            val = period["point_difference"]
            _VS_SPY_CACHE[cache_key] = val
            return val
    except (IBKRError, RuntimeError, TimeoutError, ValueError, KeyError):
        return None
    return None


async def tick_for(adapter, conid):
    metadata = await adapter.contract_metadata(conid)
    return metadata, number(metadata.get("min_tick") or "0.01")
