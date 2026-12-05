"""Focused TWS helper for US index underlyings (SPX, XSP, NDX, RUT) and index option chains."""
from __future__ import annotations

from datetime import datetime, timezone

from ib_async import Contract, Index

from constants.index_contracts import get_index_spec
from exceptions import IBKRError


def build_quote_contract(conid: int, contract_info: dict | None) -> Contract:
    """Build an IBKR market-data Contract supporting STK, OPT, and IND."""
    info = contract_info or {}
    sec_type = str(info.get("secType") or "STK")
    symbol = str(info.get("symbol") or "")
    if sec_type in ("STK", "OPT"):
        exchange = "SMART"
    elif sec_type == "IND":
        spec = get_index_spec(symbol)
        exchange = str(info.get("exchange") or info.get("listingExchange") or (spec.exchange if spec else "CBOE"))
    else:
        exchange = str(info.get("exchange") or "")
    kwargs: dict[str, object] = {
        "conId": conid, "secType": sec_type, "exchange": exchange,
        "currency": str(info.get("currency") or "USD"),
    }
    if sec_type == "STK":
        primary = str(info.get("listingExchange") or "")
        if primary and primary != "SMART":
            kwargs["primaryExchange"] = primary
    return Contract(**kwargs)


def filter_option_chains(chains: list[object], metadata: dict) -> list[dict]:
    """Filter reqSecDefOptParamsAsync results for both STK (SMART) and IND (SMART/CBOE)."""
    sec_type = str(metadata.get("secType") or "STK")
    symbol = str(metadata.get("symbol") or "")
    spec = get_index_spec(symbol) if sec_type == "IND" else None
    allowed_exchanges = set(spec.option_exchanges) if spec else {"SMART"}
    rows = [
        {
            "exchange": chain.exchange,
            "trading_class": chain.tradingClass,
            "multiplier": chain.multiplier,
            "expirations": sorted(chain.expirations),
            "strikes": sorted(chain.strikes),
        }
        for chain in chains
        if chain.exchange in allowed_exchanges and chain.multiplier == "100"
    ]
    smart_rows = [r for r in rows if r["exchange"] == "SMART"]
    return smart_rows if smart_rows else rows


def select_option_chain(
    chains: list[dict],
    metadata: dict,
    expiration: str,
    strike: float,
    trading_class: str | None = None,
) -> dict | None:
    """Pick one chain for (expiration, strike); only disambiguate supported IND specs."""
    candidates = [c for c in chains if expiration in c["expirations"] and strike in c["strikes"]]
    if not candidates:
        return None
    if trading_class:
        exact = [c for c in candidates if c["trading_class"] == trading_class]
        return exact[0] if len(exact) == 1 else None
    if len(candidates) == 1:
        return candidates[0]
    spec = get_index_spec(str(metadata.get("symbol") or "")) if metadata.get("secType") == "IND" else None
    if spec is None:
        return None
    for preferred in spec.preferred_trading_classes:
        matched = [c for c in candidates if c["trading_class"] == preferred]
        if len(matched) == 1:
            return matched[0]
    return None


async def _load_cached_index(adapter, symbol: str, currency: str) -> dict | None:
    cached = next(
        (m for m in adapter._contract_metadata_cache.values()
         if m.get("secType") == "IND" and m.get("currency") == currency
         and str(m.get("symbol", "")).upper() == symbol),
        None,
    )
    if cached is not None:
        return dict(cached)
    storage = adapter._storage
    if storage is None or not hasattr(storage, "find_cached_contract"):
        return None
    stored = await storage.find_cached_contract(symbol, "IND", currency)
    if stored is None:
        return None
    earliest_ms = stored.pop("_earliest_at", None)
    if earliest_ms is not None:
        adapter._history_cache.set_earliest(
            stored["conid"], datetime.fromtimestamp(earliest_ms / 1000, tz=timezone.utc)
        )
    adapter._contract_metadata_cache[stored["conid"]] = stored
    return dict(stored)


async def resolve_us_index(adapter, symbol: str) -> dict | None:
    """Fast 1-call qualification for supported US USD indices (SPX, XSP, NDX, RUT)."""
    adapter._require_data_connection()
    spec = get_index_spec(symbol)
    if spec is None:
        return None
    cached = await _load_cached_index(adapter, spec.symbol, spec.currency)
    if cached is not None:
        return cached

    async def _fetch():
        details = await adapter._await_data(
            adapter._ib.reqContractDetailsAsync(Index(spec.symbol, spec.exchange, spec.currency))
        )
        exact = [
            d for d in (details or [])
            if d.contract.secType == "IND" and d.contract.currency == spec.currency
            and d.contract.symbol.upper() == spec.symbol and d.contract.conId > 0
        ]
        return adapter._contract_metadata(exact[0]) if len(exact) == 1 else None

    try:
        meta = await adapter._coalescer.run(("resolve_ind", spec.symbol), _fetch)
    except (IBKRError, OSError, RuntimeError, TimeoutError):
        return None
    if meta is None:
        return None
    adapter._contract_metadata_cache[meta["conid"]] = meta
    if adapter._storage is not None and hasattr(adapter._storage, "upsert_contract_metadata"):
        await adapter._storage.upsert_contract_metadata(meta)
    return dict(meta)
