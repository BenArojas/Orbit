"""Live price, relative-strength, and tick reads for the Phase 6 Live cockpit."""
from exceptions import IBKRError
from services.plan_analysis import compare, completed_bars
from services.plan_values import number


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


async def vs_spy_3m(engine, data, connected_fn, conid):
    if data is None or not connected_fn():
        return None
    try:
        now = engine.now()
        spy_id = await data.get_conid("SPY", sec_type="STK")
        if spy_id == conid:
            return 0.0
        stock_bars = completed_bars(await data.history(conid, "1y", "1d"), now)
        spy_bars = completed_bars(await data.history(spy_id, "1y", "1d"), now)
        common = {b["date"] for b in stock_bars} & {b["date"] for b in spy_bars}
        aligned_stock = [b for b in stock_bars if b["date"] in common]
        aligned_spy = [b for b in spy_bars if b["date"] in common]
        res = compare(aligned_stock, aligned_spy)
        period = res["periods"].get("3M", {})
        if period.get("status") == "available":
            return period["point_difference"]
    except (IBKRError, RuntimeError, TimeoutError, ValueError, KeyError):
        return None
    return None


async def tick_for(adapter, conid):
    metadata = await adapter.contract_metadata(conid)
    return metadata, number(metadata.get("min_tick") or "0.01")
