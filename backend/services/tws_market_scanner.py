"""IBKR whole-market live scanner wrapper using reqScannerSubscription with leak-safe lifecycle."""
from __future__ import annotations

import asyncio
import logging
import math
import time
from collections import OrderedDict
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Callable
from uuid import uuid4
from zoneinfo import ZoneInfo

from ib_async import ScannerSubscription, TagValue

from constants.ibkr_filters import FILTER_CODES
from constants.scan_locations import DEFAULT_LOCATION_CODE, LOCATION_BY_CODE
from constants.scan_types import SCAN_TYPE_BY_CODE
from models.market_scanner import (
    BoardRequest,
    BoardSnapshot,
    BoardState,
    BrokerCandidate,
    ScannerHygieneFilters,
    ScannerPresetId,
    ScannerPresetMeta,
    ScannerRow,
    ScannerRunResponse,
)

log = logging.getLogger("services.tws_market_scanner")

_SCAN_CACHE_TTL_SEC = 15.0
_MIN_IBKR_SCAN_INTERVAL_SEC = 1.5
_MAX_ACTIVE_SUBS = 3
_SUB_WAIT_TIMEOUT_SEC = 4.0
_MAX_CACHE_ENTRIES = 16
_ET_ZONE = ZoneInfo("America/New_York")

_PRESET_SPECS: dict[ScannerPresetId, dict[str, Any]] = {
    "top_gainers": {
        "label": "Top Gainers",
        "description": "US stocks with the strongest percentage gains today.",
        "scan_code": "TOP_PERC_GAIN",
        "extra_tags": [],
    },
    "unusual_volume": {
        "label": "Unusual Volume",
        "description": "US stocks trading well above their normal share volume.",
        "scan_code": "HOT_BY_VOLUME",
        "extra_tags": [],
    },
    "gapping_up_3pct": {
        "label": "Gapping Up > 3%",
        "description": "US stocks opening at least 3% above the prior close.",
        "scan_code": "HIGH_OPEN_GAP",
        "extra_tags": [("changeOpenPercAbove", "3")],
    },
    "near_52w_highs": {
        "label": "Near 52W Highs",
        "description": "US stocks pressing near or above their 52-week highs.",
        "scan_code": "HIGH_VS_52W_HL",
        "extra_tags": [],
    },
    "high_option_activity": {
        "label": "High Option Activity",
        "description": "Liquid US stocks with the most active options volume.",
        "scan_code": "OPT_VOLUME_MOST_ACTIVE",
        "extra_tags": [],
    },
}


@dataclass(frozen=True)
class StoredBoardSnapshot:
    snapshot_id: str
    connection_id: str
    preset_id: ScannerPresetId
    filters: ScannerHygieneFilters
    source_as_of: str
    fetched_mono: float
    state: BoardState
    rows: tuple[BrokerCandidate, ...]
    raw_items: tuple[Any, ...]
    note: str | None = None


@dataclass
class _InFlightScan:
    generation: int
    task: asyncio.Task[StoredBoardSnapshot]
    subscribers: int = 0


def list_scanner_presets() -> list[ScannerPresetMeta]:
    loc = LOCATION_BY_CODE[DEFAULT_LOCATION_CODE]
    out: list[ScannerPresetMeta] = []
    for pid, spec in _PRESET_SPECS.items():
        scan_code = spec["scan_code"]
        assert scan_code in SCAN_TYPE_BY_CODE, f"Unverified scan_code {scan_code}"
        out.append(ScannerPresetMeta(
            id=pid,
            label=spec["label"],
            description=spec["description"],
            scan_code=scan_code,
            location_code=loc["location"],
            instrument=loc["instrument"],
        ))
    return out


def _build_filter_tags(preset_id: ScannerPresetId, filters: ScannerHygieneFilters) -> list[TagValue]:
    tags: list[TagValue] = []
    if "priceAbove" in FILTER_CODES and filters.min_price > 0:
        tags.append(TagValue("priceAbove", f"{filters.min_price:.2f}"))
    for code, val in _PRESET_SPECS[preset_id]["extra_tags"]:
        tags.append(TagValue(code, val))
    return tags


def _finite_pos(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) and num > 0 else None


def _finite_nonneg(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) and num >= 0 else None


def _candidate_from_scan_item(item: Any) -> BrokerCandidate | None:
    details = getattr(item, "contractDetails", None)
    contract = getattr(details, "contract", None) or getattr(item, "contract", None)
    conid = int(getattr(contract, "conId", 0) or 0)
    symbol = str(getattr(contract, "symbol", "") or "").strip().upper()
    if conid <= 0 or not symbol:
        return None
    return BrokerCandidate(
        conid=conid,
        symbol=symbol,
        company_name=getattr(details, "longName", None),
        provider_rank=int(getattr(item, "rank", 0) or 0) + 1,
        scan_value=getattr(item, "distance", None) or getattr(item, "benchmark", None) or None,
    )


def _row_from_scan_item(item: Any, quote: Any | None) -> ScannerRow | None:
    cand = _candidate_from_scan_item(item)
    if cand is None:
        return None
    last_px = _finite_pos(getattr(quote, "last", None))
    prev_close = _finite_pos(getattr(quote, "close", None))
    open_px = _finite_pos(getattr(quote, "open", None))
    high_px = _finite_pos(getattr(quote, "high", None))
    low_px = _finite_pos(getattr(quote, "low", None))
    vol = _finite_nonneg(getattr(quote, "volume", None))
    change_pct = round(((last_px - prev_close) / prev_close) * 100.0, 2) if last_px and prev_close else None
    gap_pct = round(((open_px - prev_close) / prev_close) * 100.0, 2) if open_px and prev_close else None
    swing_pct = round(((high_px - low_px) / last_px) * 100.0, 2) if high_px and low_px and last_px else None
    session_dv = round(last_px * vol, 2) if last_px is not None and vol is not None else None
    return ScannerRow(
        rank=cand.provider_rank,
        conid=cand.conid,
        symbol=cand.symbol,
        company_name=cand.company_name,
        last_price=round(last_px, 4) if last_px is not None else None,
        change_pct=change_pct,
        gap_pct=gap_pct,
        volume=vol,
        avg_dollar_volume=None,
        session_dollar_volume=session_dv,
        daily_swing_pct=swing_pct,
        scan_value=cand.scan_value,
        filter_state="unverified",
    )


def _classify_legacy_row(row: ScannerRow, filters: ScannerHygieneFilters) -> str:
    if row.last_price is not None and row.last_price < filters.min_price:
        return "filtered"
    if row.avg_dollar_volume is not None and row.avg_dollar_volume < filters.min_avg_dollar_volume:
        return "filtered"
    if row.daily_swing_pct is not None and row.daily_swing_pct < filters.min_daily_swing_pct:
        return "filtered"
    if (
        filters.max_daily_swing_pct is not None
        and row.daily_swing_pct is not None
        and row.daily_swing_pct > filters.max_daily_swing_pct
    ):
        return "filtered"
    needs_adv = filters.min_avg_dollar_volume > 0
    needs_swing = filters.min_daily_swing_pct > 0 or filters.max_daily_swing_pct is not None
    if row.last_price is None or (needs_adv and row.avg_dollar_volume is None) or (needs_swing and row.daily_swing_pct is None):
        return "unverified"
    return "verified"


class TwsMarketScanner:
    """Manages IBKR reqScannerSubscription lifecycle with coalescing, LRU cache, and clean reset."""

    def __init__(
        self,
        adapter: Any,
        *,
        mono: Callable[[], float] = time.monotonic,
        now_utc: Callable[[], datetime] | None = None,
        sleep_fn: Callable[[float], Any] = asyncio.sleep,
        wait_timeout_sec: float = _SUB_WAIT_TIMEOUT_SEC,
    ) -> None:
        self._a = adapter
        self._mono = mono
        self._now_utc = now_utc or (lambda: datetime.now(timezone.utc))
        self._sleep = sleep_fn
        self._wait_timeout_sec = wait_timeout_sec
        self._active_subs: OrderedDict[str, Any] = OrderedDict()
        self._cache: OrderedDict[tuple[Any, ...], StoredBoardSnapshot] = OrderedDict()
        self._snapshots: OrderedDict[str, StoredBoardSnapshot] = OrderedDict()
        self._in_flight: dict[tuple[Any, ...], _InFlightScan] = {}
        self._last_ibkr_scan_mono: float = -_MIN_IBKR_SCAN_INTERVAL_SEC
        self._generation: int = 0
        self._ibkr_lock = asyncio.Lock()

    def cancel_all(self) -> None:
        """Cancel active subscriptions and invalidate cached/in-flight scans for the prior connection."""
        self._generation += 1
        self._cache.clear()
        self._snapshots.clear()
        for inflight in list(self._in_flight.values()):
            if not inflight.task.done():
                inflight.task.cancel()
        self._in_flight.clear()
        for key in list(self._active_subs.keys()):
            self._cancel_sub(key)

    def get_snapshot(self, connection_id: str, snapshot_id: str) -> StoredBoardSnapshot | None:
        if not self._a.is_connected() or self._current_connection_id() != connection_id:
            return None
        snap = self._snapshots.get(snapshot_id)
        if snap is None or snap.connection_id != connection_id or self._mono() - snap.fetched_mono >= 40:
            return None
        return snap

    def _current_connection_id(self) -> str | None:
        if not self._a.is_connected():
            return None
        cid = getattr(self._a, "_connection_id", None)
        return str(cid) if cid else f"gen-{self._generation}"

    def _cancel_sub(self, key: str) -> None:
        sub = self._active_subs.pop(key, None)
        if sub is None:
            return
        cancel_fn = getattr(self._a._ib, "cancelScannerSubscription", None)
        if callable(cancel_fn):
            try:
                cancel_fn(sub)
            except Exception:
                pass

    def _build_cache_key(
        self, connection_id: str, preset_id: ScannerPresetId, filters: ScannerHygieneFilters
    ) -> tuple[Any, ...]:
        loc = LOCATION_BY_CODE[DEFAULT_LOCATION_CODE]
        tags = tuple((t.tag, t.value) for t in _build_filter_tags(preset_id, filters))
        effective_rows = min(50, max(25, filters.limit))
        session_date = self._now_utc().astimezone(_ET_ZONE).date().isoformat()
        return (connection_id, loc["location"], loc["instrument"], preset_id, tags, effective_rows, session_date)

    async def _await_scan_data(self, sub_key: str, preset_id: ScannerPresetId, scan_data: Any) -> tuple[list[Any], bool]:
        ready = asyncio.Event()
        if len(scan_data) > 0:
            ready.set()
        update_evt = getattr(scan_data, "updateEvent", None)
        on_update = lambda *_args: ready.set()
        if update_evt is not None:
            update_evt += on_update
        timed_out = False
        try:
            await asyncio.wait_for(ready.wait(), timeout=self._wait_timeout_sec)
        except asyncio.TimeoutError:
            timed_out = True
            log.info("Scanner preset %s returned %d rows at timeout", preset_id, len(scan_data))
        finally:
            if update_evt is not None:
                try:
                    update_evt -= on_update
                except Exception:
                    pass
            self._cancel_sub(sub_key)
        return list(scan_data), timed_out

    async def _fetch_raw_items(self, preset_id: ScannerPresetId, filters: ScannerHygieneFilters) -> tuple[list[Any], bool]:
        loc = LOCATION_BY_CODE[DEFAULT_LOCATION_CODE]
        spec = _PRESET_SPECS[preset_id]
        req_sub = getattr(self._a._ib, "reqScannerSubscription", None)
        if not callable(req_sub):
            return [], True
        sub_key = f"{preset_id}:{uuid4().hex[:8]}"
        while len(self._active_subs) >= _MAX_ACTIVE_SUBS:
            self._cancel_sub(next(iter(self._active_subs)))
        sub_spec = ScannerSubscription(
            numberOfRows=min(50, max(25, filters.limit)),
            instrument=loc["instrument"], locationCode=loc["location"], scanCode=spec["scan_code"],
        )
        scan_data = req_sub(sub_spec, scannerSubscriptionFilterOptions=_build_filter_tags(preset_id, filters))
        self._active_subs[sub_key] = scan_data
        return await self._await_scan_data(sub_key, preset_id, scan_data)

    def _store_snapshot(self, cache_key: tuple[Any, ...], snap: StoredBoardSnapshot) -> None:
        self._cache[cache_key] = snap
        self._cache.move_to_end(cache_key)
        while len(self._cache) > _MAX_CACHE_ENTRIES:
            self._cache.popitem(last=False)
        self._remember_snapshot(snap)

    def _remember_snapshot(self, snap: StoredBoardSnapshot) -> None:
        self._snapshots[snap.snapshot_id] = snap
        self._snapshots.move_to_end(snap.snapshot_id)
        while len(self._snapshots) > _MAX_CACHE_ENTRIES:
            self._snapshots.popitem(last=False)

    async def _execute_broker_scan(
        self,
        cache_key: tuple[Any, ...],
        connection_id: str,
        generation: int,
        preset_id: ScannerPresetId,
        filters: ScannerHygieneFilters,
    ) -> StoredBoardSnapshot:
        async with self._ibkr_lock:
            if generation != self._generation or self._current_connection_id() != connection_id:
                return self._disconnected_stored(connection_id, preset_id, filters)
            wait = _MIN_IBKR_SCAN_INTERVAL_SEC - (self._mono() - self._last_ibkr_scan_mono)
            if wait > 0:
                await self._sleep(wait)
            if generation != self._generation or self._current_connection_id() != connection_id:
                return self._disconnected_stored(connection_id, preset_id, filters)
            raw_items, timed_out = await self._fetch_raw_items(preset_id, filters)
            fetched_mono = self._mono()
            self._last_ibkr_scan_mono = fetched_mono
            source_as_of = self._now_utc().isoformat()
        if generation != self._generation or self._current_connection_id() != connection_id:
            return self._disconnected_stored(connection_id, preset_id, filters)
        candidates = tuple(c for item in raw_items if (c := _candidate_from_scan_item(item)) is not None)
        state: BoardState = "unavailable" if (timed_out and not candidates) else "fresh"
        note = "Scanner source timed out with no rows." if state == "unavailable" else None
        snap = StoredBoardSnapshot(
            snapshot_id=uuid4().hex,
            connection_id=connection_id,
            preset_id=preset_id,
            filters=filters.model_copy(),
            source_as_of=source_as_of,
            fetched_mono=fetched_mono,
            state=state,
            rows=candidates,
            raw_items=tuple(raw_items),
            note=note,
        )
        if state != "unavailable":
            self._store_snapshot(cache_key, snap)
        return snap

    def _disconnected_stored(
        self, connection_id: str, preset_id: ScannerPresetId, filters: ScannerHygieneFilters
    ) -> StoredBoardSnapshot:
        return StoredBoardSnapshot(
            snapshot_id="",
            connection_id=connection_id,
            preset_id=preset_id,
            filters=filters.model_copy(),
            source_as_of=self._now_utc().isoformat(),
            fetched_mono=self._mono(),
            state="disconnected",
            rows=(),
            raw_items=(),
            note="Connect to TWS / IB Gateway to stream whole-market scanner results.",
        )

    async def _acquire_snapshot(
        self, preset_id: ScannerPresetId, filters: ScannerHygieneFilters, *, force_refresh: bool = False
    ) -> tuple[StoredBoardSnapshot | None, bool]:
        connection_id = self._current_connection_id()
        if connection_id is None:
            return None, False
        generation = self._generation
        cache_key = self._build_cache_key(connection_id, preset_id, filters)
        entry = self._cache.get(cache_key)
        if not force_refresh and entry is not None and (self._mono() - entry.fetched_mono) < _SCAN_CACHE_TTL_SEC:
            self._cache.move_to_end(cache_key)
            return entry, True
        inflight = self._in_flight.get(cache_key)
        if inflight is None or inflight.generation != generation or inflight.task.done():
            task = asyncio.create_task(
                self._execute_broker_scan(cache_key, connection_id, generation, preset_id, filters)
            )
            inflight = _InFlightScan(generation=generation, task=task, subscribers=0)
            self._in_flight[cache_key] = inflight
        inflight.subscribers += 1
        try:
            snap = await asyncio.shield(inflight.task)
            if generation != self._generation or self._current_connection_id() != connection_id:
                return None, False
            return snap, False
        except asyncio.CancelledError:
            if generation != self._generation:
                return None, False
            raise
        finally:
            inflight.subscribers -= 1
            if inflight.subscribers <= 0:
                if not inflight.task.done():
                    inflight.task.cancel()
                if self._in_flight.get(cache_key) is inflight:
                    self._in_flight.pop(cache_key, None)

    def _filtered_snapshot(self, source: StoredBoardSnapshot, filters: ScannerHygieneFilters):
        if source.filters == filters:
            self._remember_snapshot(source)
            return source
        for item in reversed(self._snapshots.values()):
            if (item.connection_id == source.connection_id and item.rows is source.rows
                    and item.fetched_mono == source.fetched_mono and item.preset_id == source.preset_id
                    and item.filters == filters):
                return item
        derived = replace(source, snapshot_id=uuid4().hex, filters=filters.model_copy())
        self._remember_snapshot(derived)
        return derived

    async def board(self, request: BoardRequest) -> BoardSnapshot:
        served_at = self._now_utc().isoformat()
        snap, cached = await self._acquire_snapshot(request.preset_id, request.filters)
        if snap is None or snap.state == "disconnected":
            return BoardSnapshot(
                connection_id=None,
                snapshot_id=None,
                preset_id=request.preset_id,
                source_as_of=None,
                served_at=served_at,
                cached=False,
                state="disconnected",
                note="Connect to TWS / IB Gateway to stream whole-market scanner results.",
                rows=[],
            )
        if snap.state != "unavailable":
            snap = self._filtered_snapshot(snap, request.filters)
        return BoardSnapshot(
            connection_id=snap.connection_id,
            snapshot_id=snap.snapshot_id or None,
            preset_id=snap.preset_id,
            source_as_of=snap.source_as_of,
            served_at=self._now_utc().isoformat(),
            cached=cached,
            state=snap.state,
            note=snap.note,
            rows=list(snap.rows[: request.filters.limit]),
        )

    def _filter_rows(
        self, raw_items: tuple[Any, ...], filters: ScannerHygieneFilters
    ) -> tuple[list[ScannerRow], int, int]:
        rows: list[ScannerRow] = []
        filtered_out = 0
        unverified = 0
        pool = getattr(self._a, "_quote_pool", None)
        for item in raw_items:
            details = getattr(item, "contractDetails", None)
            contract = getattr(details, "contract", None) or getattr(item, "contract", None)
            conid = int(getattr(contract, "conId", 0) or 0)
            quote = pool.get_warm(conid, max_age_sec=60.0) if (pool and conid > 0) else None
            row = _row_from_scan_item(item, quote)
            if row is None:
                continue
            status = _classify_legacy_row(row, filters)
            if status == "filtered":
                filtered_out += 1
                continue
            row.filter_state = status  # type: ignore[assignment]
            if status == "unverified":
                unverified += 1
            rows.append(row)
            if len(rows) >= filters.limit:
                break
        return rows, filtered_out, unverified

    async def run_preset(
        self, preset_id: ScannerPresetId, filters: ScannerHygieneFilters, *, force_refresh: bool = False,
    ) -> ScannerRunResponse:
        loc, spec = LOCATION_BY_CODE[DEFAULT_LOCATION_CODE], _PRESET_SPECS[preset_id]
        snap, cached = await self._acquire_snapshot(preset_id, filters, force_refresh=force_refresh)
        if snap is None or snap.state == "disconnected":
            return ScannerRunResponse(
                preset_id=preset_id, label=spec["label"], scan_code=spec["scan_code"], location_code=loc["location"],
                as_of=self._now_utc().isoformat(), cached=False, filtered_out_count=0, unverified_count=0, items=[],
                note="Connect to TWS / IB Gateway to stream whole-market scanner results.",
            )
        rows, filtered_out, unverified = self._filter_rows(snap.raw_items, filters)
        return ScannerRunResponse(
            preset_id=preset_id, label=spec["label"], scan_code=spec["scan_code"], location_code=loc["location"],
            as_of=snap.source_as_of, cached=cached, filtered_out_count=filtered_out,
            unverified_count=unverified, items=rows, note=snap.note,
        )
