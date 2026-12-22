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
_LAST_PRICE_TICK_TYPES = frozenset({4, 48, 68, 77})
_SAMPLE_OWNER = "discovery:sample"
_MAX_VISIBLE_DISCOVERY_LINES = 5
_BOOK_FRESH_SEC = 5.0
_DISCOVERY_TRADE_FRESH_SEC = 45.0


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
    snapshot_ready: asyncio.Event = field(default_factory=asyncio.Event)
    observed_ns: int = 0
    observed_utc: datetime | None = None
    trade_ns: int = 0
    trade_utc: datetime | None = None
    trade_price: float | None = None
    trade_ready: asyncio.Event = field(default_factory=asyncio.Event)
    book_observed_ns: int = 0
    book_observed_utc: datetime | None = None
    last_book: tuple = (None, None, None, None)
    captured_errors: list[int] = field(default_factory=list)
    pins: set[str] = field(default_factory=set)
    subscribers: set[asyncio.Queue] = field(default_factory=set)
    discovery_owners: set[str] = field(default_factory=set)
    created_by_discovery: bool = False
    lease: asyncio.TimerHandle | None = None


def _has_price(ticker: object) -> bool:
    return any(
        _quote_val(getattr(ticker, attr, None)) is not None
        for attr in ("last", "bid", "ask", "close")
    )


def _book_tuple(ticker: object) -> tuple:
    return tuple(_quote_val(getattr(ticker, f, None)) for f in ("bid", "ask", "bidSize", "askSize"))


def _observe_trade(entry: _PoolEntry, now_ns: int, now_utc: datetime) -> None:
    ticker = entry.ticker
    price = _quote_val(getattr(ticker, "last", None))
    if price is None or price <= 0:
        entry.trade_price = None
        entry.trade_utc = None
        entry.trade_ns = 0
        entry.trade_ready.clear()
        return
    ticks = getattr(ticker, "ticks", None)
    refreshed = any(getattr(t, "tickType", None) in _LAST_PRICE_TICK_TYPES for t in ticks) if ticks else price != entry.trade_price
    if refreshed:
        entry.trade_ns, entry.trade_utc, entry.trade_price = now_ns, now_utc, price
    if entry.trade_ns and all(_quote_val(getattr(ticker, key, None)) for key in ("high", "low")):
        entry.trade_ready.set()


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
        from services.tws_index_contracts import build_quote_contract
        return build_quote_contract(conid, contract_info)

    def _evict_if_needed(self) -> None:
        while len(self._entries) >= self._max_lines:
            victim = next((cid for cid, e in self._entries.items() if not e.pins and not e.subscribers), None)
            if victim is None:
                # Never exceed IBKR's hard market-data line cap even if all entries were pinned.
                victim = next(iter(self._entries))
            self._drop_entry(victim)

    def _market_request_id(self, ticker: object) -> int | None:
        wrapper = getattr(self._a._ib, "wrapper", None)
        mapping = getattr(wrapper, "ticker2ReqId", {})
        if isinstance(mapping, dict):
            return next((rid for obj, rid in mapping.get("mktData", {}).items() if obj is ticker), None)
        return None

    def _cleanup_ib_wrapper(self, ticker: object, contract: Contract, request_id: int | None) -> None:
        wrapper = getattr(self._a._ib, "wrapper", None)
        reverse = getattr(wrapper, "reqId2Ticker", None)
        if request_id is not None and isinstance(reverse, dict) and reverse.get(request_id) is ticker:
            reverse.pop(request_id)
        mapping = getattr(wrapper, "ticker2ReqId", {})
        if isinstance(mapping, dict) and any(obj is ticker for entries in mapping.values() for obj in entries):
            return
        tickers = getattr(wrapper, "tickers", None)
        if isinstance(tickers, dict) and tickers.get(hash(contract)) is ticker:
            tickers.pop(hash(contract))

    def _drop_entry(self, conid: int) -> None:
        entry = self._entries.pop(conid, None)
        if entry is None:
            return
        if entry.lease:
            entry.lease.cancel()
        entry.trade_ready.set()
        try:
            entry.ticker.updateEvent -= entry.update_handler
        except Exception:
            pass
        try:
            self._a._ib.errorEvent -= entry.error_handler
        except Exception:
            pass
        cancel_contract = getattr(entry.ticker, "contract", None) or entry.contract
        request_id = self._market_request_id(entry.ticker)
        if self._a._ib.isConnected():
            try:
                self._a._ib.cancelMktData(cancel_contract)
            except Exception:
                pass
        self._cleanup_ib_wrapper(entry.ticker, cancel_contract, request_id)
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
        _observe_trade(entry, now_ns, now_utc)
        curr_book = _book_tuple(ticker)
        if _book_refreshed(ticker, entry.last_book, curr_book, entry.book_observed_ns > 0):
            entry.book_observed_ns = now_ns
            entry.book_observed_utc = now_utc
            entry.last_book = curr_book
        entry.first_tick.set()
        if entry.book_observed_ns and (
            entry.contract.secType != "OPT"
            or _quote_val(getattr(getattr(ticker, "modelGreeks", None), "impliedVol", None)) is not None
        ):
            entry.snapshot_ready.set()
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
            if existing.created_by_discovery:
                existing.created_by_discovery = False
                existing.discovery_owners.clear()
                if existing.lease:
                    existing.lease.cancel()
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
                entry.snapshot_ready.set()
                entry.trade_ready.set()

        entry.update_handler = _on_update
        entry.error_handler = _on_error
        ticker.updateEvent += _on_update
        self._a._ib.errorEvent += _on_error
        self._entries[conid] = entry
        return entry

    def acquire_stream(self, conid: int, contract_info: dict | None = None):
        entry = self._ensure_entry(conid, contract_info)
        entry.pins.add("stream_hub")
        return entry.ticker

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
        snap, _obs, is_stale = self.get_warm_with_meta(conid, max_age_sec=max_age_sec)
        return None if (snap is None or is_stale) else snap

    def get_warm_with_meta(
        self, conid: int, *, max_age_sec: float = 5.0
    ) -> tuple[QuoteSnapshot | None, datetime | None, bool]:
        entry = self._entries.get(conid)
        if entry is None or entry.observed_ns == 0:
            return None, None, False
        now_ns = monotonic_ns()
        stale_obs = (now_ns - entry.observed_ns) / 1e9 > max_age_sec
        stale_book = entry.book_observed_ns > 0 and (now_ns - entry.book_observed_ns) / 1e9 > max_age_sec
        if stale_obs or stale_book:
            return _build_snapshot(entry.ticker, entry.book_observed_utc, entry.captured_errors), entry.observed_utc, True
        self._entries.move_to_end(conid)
        return _build_snapshot(entry.ticker, entry.book_observed_utc, entry.captured_errors), entry.observed_utc, False

    def get_discovery_trade(
        self,
        conid: int,
        *,
        max_age_sec: float = _DISCOVERY_TRADE_FRESH_SEC,
        book_max_age_sec: float = _BOOK_FRESH_SEC,
    ) -> tuple[QuoteSnapshot | None, datetime | None, bool]:
        entry = self._entries.get(conid)
        if not entry or not entry.trade_ns:
            return None, None, False
        now = monotonic_ns()
        connected = self._a._ib.isConnected()
        fresh_book = connected and 0 <= now - entry.book_observed_ns < book_max_age_sec * 1e9
        snapshot = _build_snapshot(entry.ticker, entry.book_observed_utc if fresh_book else None, entry.captured_errors)
        stale = (
            not connected
            or not 0 <= now - entry.trade_ns < max_age_sec * 1e9
            or snapshot.last != entry.trade_price
        )
        if not stale:
            self._entries.move_to_end(conid)
        return snapshot, entry.trade_utc, stale

    async def sample_discovery_trade(
        self,
        conid: int,
        contract_info: dict,
        *,
        max_age_sec: float = _DISCOVERY_TRADE_FRESH_SEC,
        book_max_age_sec: float = _BOOK_FRESH_SEC,
    ) -> tuple[QuoteSnapshot | None, datetime | None, bool]:
        if conid not in self._entries:
            self.try_discovery_quote(conid, contract_info, _SAMPLE_OWNER)
        entry = self._entries.get(conid)
        if not entry:
            return None, None, False
        if entry.created_by_discovery:
            entry.discovery_owners.add(_SAMPLE_OWNER)
        try:
            if not entry.trade_ready.is_set():
                try:
                    await asyncio.wait_for(entry.trade_ready.wait(), timeout=0.75)
                except asyncio.TimeoutError:
                    pass
            if self._entries.get(conid) is not entry:
                return None, None, False
            return self.get_discovery_trade(
                conid, max_age_sec=max_age_sec, book_max_age_sec=book_max_age_sec,
            )
        finally:
            if self._entries.get(conid) is entry:
                self._release_discovery_owner(entry, _SAMPLE_OWNER)

    def try_discovery_quote(
        self,
        conid: int,
        contract_info: dict | None,
        owner: str,
        *,
        max_discovery_lines: int = 6,
        min_free_reserve: int = 10,
    ) -> QuoteSnapshot | None:
        """Non-evicting discovery quote admission: reuses existing lines or admits only within spare reserve."""
        if not self._a._ib.isConnected():
            return None
        if not contract_info or contract_info.get("secType") != "STK" or not self.is_active():
            return None
        existing = self._entries.get(conid)
        if existing is not None:
            if existing.created_by_discovery:
                existing.discovery_owners.add(owner)
            return self.get_warm(conid)
        discovery_count = sum(1 for e in self._entries.values() if e.created_by_discovery)
        spare = self._max_lines - len(self._entries)
        if discovery_count >= min(6, max_discovery_lines) or spare <= max(10, min_free_reserve):
            return None
        contract = self._contract_for(conid, contract_info)
        if contract.secType != "STK":
            return None
        entry = self._ensure_entry(conid, contract_info)
        entry.created_by_discovery = True
        entry.discovery_owners.add(owner)
        self.renew_discovery(conid)
        return self.get_warm(conid)

    def prioritize_visible_quotes(self, contracts: dict[int, dict], owner: str) -> None:
        if not self._a._ib.isConnected() or not self.is_active():
            return
        visible = dict(list(contracts.items())[:_MAX_VISIBLE_DISCOVERY_LINES])
        for cid, entry in list(self._entries.items()):
            if cid not in visible:
                self._release_discovery_owner(entry, owner)
        for cid, meta in visible.items():
            if cid in self._entries:
                if self._entries[cid].created_by_discovery:
                    self._entries[cid].discovery_owners.add(owner)
                self.renew_discovery(cid)
            else:
                self.try_discovery_quote(cid, meta, owner)

    def renew_discovery(self, conid: int) -> None:
        entry = self._entries.get(conid)
        if not entry or not entry.created_by_discovery:
            return
        if entry.lease:
            entry.lease.cancel()
        entry.lease = asyncio.get_running_loop().call_later(8, self._expire_discovery, conid, entry)

    def _expire_discovery(self, conid: int, entry: _PoolEntry) -> None:
        if self._entries.get(conid) is not entry:
            return
        entry.discovery_owners.clear()
        if entry.pins or entry.subscribers:
            entry.created_by_discovery = False
            return
        self._drop_entry(conid)

    def _release_discovery_owner(self, entry: _PoolEntry, owner: str) -> None:
        if owner not in entry.discovery_owners:
            return
        entry.discovery_owners.discard(owner)
        if entry.created_by_discovery and not entry.discovery_owners and not entry.pins and not entry.subscribers:
            self._drop_entry(entry.conid)

    def release_discovery(self, owner: str) -> None:
        """Release discovery ownership and drop only unshared discovery-created lines."""
        for entry in list(self._entries.values()):
            self._release_discovery_owner(entry, owner)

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
            async with asyncio.timeout(timeout_sec):
                await entry.first_tick.wait()
                if not entry.snapshot_ready.is_set():
                    await asyncio.wait_for(entry.snapshot_ready.wait(), timeout=0.75)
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
