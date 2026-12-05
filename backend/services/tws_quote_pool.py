"""Persistent LRU streaming quote pool and one-time entitlement probe for TWS."""
from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from time import monotonic_ns

from ib_async import Contract

from models.tws_execution_assistant import MarketDataType, QuoteSnapshot
from services.market_data_quality import quote_quality
from services.tws_field_values import _EXPECTED_MDT_ERRORS, _MDT_MAP, _quote_val

log = logging.getLogger("services.tws_quote_pool")
# Live & delayed IBKR tick types that refresh bid/ask book freshness (bid/ask price & size).
_BOOK_TICK_TYPES = frozenset({0, 1, 2, 3, 66, 67, 69, 70})


@dataclass(frozen=True)
class PooledQuote:
    conid: int
    snapshot: QuoteSnapshot
    observed_monotonic_ns: int
    entitlement: MarketDataType


@dataclass
class _PoolEntry:
    conid: int
    contract: Contract
    ticker: object
    update_handler: object
    error_handler: object
    first_tick: asyncio.Event = field(default_factory=asyncio.Event)
    observed_ns: int = 0
    observed_utc: datetime | None = None
    book_observed_ns: int = 0
    book_observed_utc: datetime | None = None
    last_book: tuple = (None, None, None, None)
    captured_errors: list[int] = field(default_factory=list)
    pins: set[str] = field(default_factory=set)
    subscribers: set[asyncio.Queue] = field(default_factory=set)


def _has_price(ticker: object) -> bool:
    return any(
        _quote_val(getattr(ticker, attr, None)) is not None
        for attr in ("last", "bid", "ask", "close")
    )


def _book_tuple(ticker: object) -> tuple:
    return tuple(_quote_val(getattr(ticker, f, None)) for f in ("bid", "ask", "bidSize", "askSize"))


def _book_refreshed(ticker: object, prev_book: tuple, curr_book: tuple, had_book: bool) -> bool:
    if curr_book[0] is None or curr_book[1] is None:
        return False
    ticks = getattr(ticker, "ticks", None)
    if ticks:
        return any(getattr(tk, "tickType", None) in _BOOK_TICK_TYPES for tk in ticks)
    return (not had_book) or (curr_book != prev_book)


def _build_snapshot(ticker: object, book_utc: datetime | None, captured_errors: list[int]) -> QuoteSnapshot:
    vals = tuple(_quote_val(getattr(ticker, f, None)) for f in ("last", "close", "open", "high", "low", "bid", "ask"))
    if any(v is not None for v in vals):
        mdt = _MDT_MAP.get(getattr(ticker, "marketDataType", 0) or 0, "unknown")
        model = getattr(ticker, "modelGreeks", None)
        return QuoteSnapshot(
            last=vals[0], close=vals[1], open=vals[2], high=vals[3],
            low=vals[4], bid=vals[5], ask=vals[6],
            market_data_type=mdt,
            is_delayed=mdt in ("delayed", "delayed_frozen"),
            **quote_quality(book_utc, mdt, vals[5], vals[6]),
            bid_size=_quote_val(getattr(ticker, "bidSize", None)),
            ask_size=_quote_val(getattr(ticker, "askSize", None)),
            volume=_quote_val(getattr(ticker, "volume", None)),
            greeks={k: _quote_val(getattr(model, k, None))
                    for k in ("delta", "gamma", "theta", "vega", "impliedVol")}
            if model is not None else None,
        )
    code = next((c for c in captured_errors if c in _EXPECTED_MDT_ERRORS), None)
    return QuoteSnapshot(
        market_data_type="unavailable",
        error_code=code,
        unavailable_reason="Market data unavailable.",
    )


class TwsQuotePool:
    """Maintains an LRU pool of live reqMktData streams strictly inside IBKR's line cap."""

    def __init__(self, adapter, *, max_lines: int = 75) -> None:
        self._a = adapter
        self._max_lines = max(1, max_lines)
        self._entries: OrderedDict[int, _PoolEntry] = OrderedDict()
        self._entitlement_mdt: int | None = None
        self._probe_lock = asyncio.Lock()

    def is_active(self) -> bool:
        return self._entitlement_mdt is not None and callable(getattr(self._a._ib, "reqMktData", None))

    async def probe_entitlement(self) -> int:
        if self._entitlement_mdt is not None:
            return self._entitlement_mdt
        async with self._probe_lock:
            if self._entitlement_mdt is not None:
                return self._entitlement_mdt
            self._entitlement_mdt = 4
            if self._a._ib.isConnected():
                self._a._ib.reqMarketDataType(4)
            return self._entitlement_mdt

    @staticmethod
    def _contract_for(conid: int, contract_info: dict | None) -> Contract:
        info = contract_info or {}
        sec_type = info.get("secType", "STK")
        exchange = "SMART" if sec_type in ("STK", "OPT") else info.get("exchange", "")
        primary = info.get("listingExchange") or ""
        kwargs = {"conId": conid, "secType": sec_type, "exchange": exchange, "currency": info.get("currency", "USD")}
        if sec_type == "STK" and primary and primary != "SMART":
            kwargs["primaryExchange"] = primary
        return Contract(**kwargs)

    def _evict_if_needed(self) -> None:
        while len(self._entries) >= self._max_lines:
            victim = next((cid for cid, e in self._entries.items() if not e.pins and not e.subscribers), None)
            if victim is None:
                # Never exceed IBKR's hard market-data line cap even if all entries were pinned.
                victim = next(iter(self._entries))
            self._drop_entry(victim)

    def _cleanup_ib_wrapper(self, ticker: object, contract: Contract) -> None:
        wrapper = getattr(self._a._ib, "wrapper", None)
        if wrapper is None:
            return
        try:
            if hasattr(wrapper, "endSubscription"):
                wrapper.endSubscription(ticker)
        except Exception:
            pass
        tickers = getattr(wrapper, "tickers", None)
        if isinstance(tickers, dict):
            tickers.pop(contract, None)

    def _drop_entry(self, conid: int) -> None:
        entry = self._entries.pop(conid, None)
        if entry is None:
            return
        try:
            entry.ticker.updateEvent -= entry.update_handler
        except Exception:
            pass
        try:
            self._a._ib.errorEvent -= entry.error_handler
        except Exception:
            pass
        cancel_contract = getattr(entry.ticker, "contract", None) or entry.contract
        if self._a._ib.isConnected():
            try:
                self._a._ib.cancelMktData(cancel_contract)
            except Exception:
                pass
        self._cleanup_ib_wrapper(entry.ticker, cancel_contract)
        for q in list(entry.subscribers):
            if q.full():
                q.get_nowait()
            q.put_nowait(None)

    def _handle_update(self, conid: int, entry: _PoolEntry) -> None:
        ticker = entry.ticker
        if not _has_price(ticker):
            return
        now_ns = monotonic_ns()
        now_utc = datetime.now(timezone.utc)
        entry.observed_ns = now_ns
        entry.observed_utc = now_utc
        curr_book = _book_tuple(ticker)
        if _book_refreshed(ticker, entry.last_book, curr_book, entry.book_observed_ns > 0):
            entry.book_observed_ns = now_ns
            entry.book_observed_utc = now_utc
            entry.last_book = curr_book
        entry.first_tick.set()
        if entry.subscribers:
            snap = _build_snapshot(ticker, entry.book_observed_utc, entry.captured_errors)
            item = PooledQuote(conid=conid, snapshot=snap, observed_monotonic_ns=now_ns,
                               entitlement=snap.market_data_type)
            for q in list(entry.subscribers):
                if q.full():
                    q.get_nowait()
                q.put_nowait(item)

    def _ensure_entry(self, conid: int, contract_info: dict | None = None) -> _PoolEntry:
        existing = self._entries.get(conid)
        if existing is not None:
            self._entries.move_to_end(conid)
            return existing
        self._evict_if_needed()
        contract = self._contract_for(conid, contract_info)
        if contract.secType == "OPT":
            self._a._ib.reqMarketDataType(1)
        elif self._entitlement_mdt is None:
            self._entitlement_mdt = 4
            self._a._ib.reqMarketDataType(4)
        ticker = self._a._ib.reqMktData(contract, snapshot=False)
        entry = _PoolEntry(conid=conid, contract=contract, ticker=ticker, update_handler=None, error_handler=None)

        def _on_update(*_args) -> None:
            self._handle_update(conid, entry)

        def _on_error(_req_id: int, code: int, _msg: str, err_contract: object) -> None:
            if getattr(err_contract, "conId", None) == conid and code in _EXPECTED_MDT_ERRORS:
                entry.captured_errors.append(code)
                entry.first_tick.set()

        entry.update_handler = _on_update
        entry.error_handler = _on_error
        ticker.updateEvent += _on_update
        self._a._ib.errorEvent += _on_error
        self._entries[conid] = entry
        return entry

    def pin(self, conid: int, contract_info: dict | None = None, *, owner: str) -> None:
        if not self._a._ib.isConnected():
            return
        entry = self._ensure_entry(conid, contract_info)
        entry.pins.add(owner)

    def unpin(self, conid: int, *, owner: str) -> None:
        entry = self._entries.get(conid)
        if entry is not None:
            entry.pins.discard(owner)

    def get_warm(self, conid: int, *, max_age_sec: float = 5.0) -> QuoteSnapshot | None:
        entry = self._entries.get(conid)
        if entry is None or entry.observed_ns == 0:
            return None
        if (monotonic_ns() - entry.observed_ns) / 1e9 > max_age_sec:
            return None
        if entry.book_observed_ns > 0 and (monotonic_ns() - entry.book_observed_ns) / 1e9 > max_age_sec:
            return None
        self._entries.move_to_end(conid)
        return _build_snapshot(entry.ticker, entry.book_observed_utc, entry.captured_errors)

    async def get_quote(
        self,
        conid: int,
        *,
        contract_info: dict | None = None,
        max_age_sec: float = 5.0,
        timeout_sec: float = 3.0,
    ) -> QuoteSnapshot:
        if not self._a._ib.isConnected():
            return QuoteSnapshot()
        warm = self.get_warm(conid, max_age_sec=max_age_sec)
        if warm is not None:
            return warm
        entry = self._ensure_entry(conid, contract_info)
        try:
            await asyncio.wait_for(entry.first_tick.wait(), timeout=timeout_sec)
        except asyncio.TimeoutError:
            pass
        return _build_snapshot(entry.ticker, entry.book_observed_utc, entry.captured_errors)

    async def subscribe_ticks(
        self, conid: int, contract_info: dict | None = None, *, timeout_sec: float = 5.0
    ) -> AsyncIterator[PooledQuote | None]:
        self._a._require_data_connection()
        entry = self._ensure_entry(conid, contract_info)
        queue: asyncio.Queue[PooledQuote | None] = asyncio.Queue(maxsize=1)
        entry.subscribers.add(queue)
        try:
            if entry.observed_ns > 0:
                snap = _build_snapshot(entry.ticker, entry.book_observed_utc, entry.captured_errors)
                yield PooledQuote(conid=conid, snapshot=snap, observed_monotonic_ns=entry.observed_ns,
                                  entitlement=snap.market_data_type)
            while self._entries.get(conid) is entry:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=timeout_sec)
                except asyncio.TimeoutError:
                    yield None
                    continue
                if item is None:
                    return
                yield item
        finally:
            entry.subscribers.discard(queue)

    def reset(self) -> None:
        for conid in list(self._entries.keys()):
            self._drop_entry(conid)
        self._entitlement_mdt = None
