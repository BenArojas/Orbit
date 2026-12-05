"""IBKR whole-market live scanner wrapper using reqScannerSubscription with leak-safe lifecycle."""
from __future__ import annotations

import asyncio
import logging
import time
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any

from ib_async import ScannerSubscription, TagValue

from constants.ibkr_filters import FILTER_CODES
from constants.scan_locations import DEFAULT_LOCATION_CODE, LOCATION_BY_CODE
from constants.scan_types import SCAN_TYPE_BY_CODE
from models.market_scanner import (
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


def _passes_hygiene(row: ScannerRow, filters: ScannerHygieneFilters) -> bool:
    if row.last_price is not None and row.last_price < filters.min_price:
        return False
    if row.avg_dollar_volume is not None and row.avg_dollar_volume < filters.min_avg_dollar_volume:
        return False
    if row.daily_swing_pct is not None and row.daily_swing_pct < filters.min_daily_swing_pct:
        return False
    if (
        filters.max_daily_swing_pct is not None
        and row.daily_swing_pct is not None
        and row.daily_swing_pct > filters.max_daily_swing_pct
    ):
        return False
    return True


def _row_from_scan_item(item: Any, quote: Any | None) -> ScannerRow | None:
    details = getattr(item, "contractDetails", None)
    contract = getattr(details, "contract", None) or getattr(item, "contract", None)
    conid = int(getattr(contract, "conId", 0) or 0)
    symbol = str(getattr(contract, "symbol", "") or "").upper()
    if conid <= 0 or not symbol:
        return None
    last_px = getattr(quote, "last", None) or getattr(quote, "close", None)
    prev_close = getattr(quote, "close", None)
    open_px = getattr(quote, "open", None)
    high_px = getattr(quote, "high", None)
    low_px = getattr(quote, "low", None)
    vol = getattr(quote, "volume", None)
    change_pct = round(((last_px - prev_close) / prev_close) * 100.0, 2) if last_px and prev_close else None
    gap_pct = round(((open_px - prev_close) / prev_close) * 100.0, 2) if open_px and prev_close else None
    swing_pct = round(((high_px - low_px) / last_px) * 100.0, 2) if high_px and low_px and last_px else None
    dollar_vol = round(last_px * vol, 2) if last_px and vol else None
    return ScannerRow(
        rank=int(getattr(item, "rank", 0) or 0) + 1,
        conid=conid,
        symbol=symbol,
        company_name=getattr(details, "longName", None),
        last_price=round(float(last_px), 4) if last_px is not None else None,
        change_pct=change_pct,
        gap_pct=gap_pct,
        volume=float(vol) if vol is not None else None,
        avg_dollar_volume=dollar_vol,
        daily_swing_pct=swing_pct,
        scan_value=getattr(item, "distance", None) or getattr(item, "benchmark", None) or None,
    )


class TwsMarketScanner:
    """Manages IBKR reqScannerSubscription lifecycle with pacing cache and zero subscription leaks."""

    def __init__(self, adapter: Any) -> None:
        self._a = adapter
        self._active_subs: OrderedDict[str, Any] = OrderedDict()
        self._cache: dict[str, tuple[float, list[Any]]] = {}
        self._last_ibkr_scan_mono: float = 0.0
        self._lock = asyncio.Lock()

    def cancel_all(self) -> None:
        """Cancel every active IBKR scanner subscription immediately."""
        for key in list(self._active_subs.keys()):
            self._cancel_sub(key)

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

    async def _await_scan_data(self, preset_id: ScannerPresetId, scan_data: Any) -> list[Any]:
        ready = asyncio.Event()
        if len(scan_data) > 0:
            ready.set()
        update_evt = getattr(scan_data, "updateEvent", None)
        on_update = lambda *_args: ready.set() if len(scan_data) > 0 else None
        if update_evt is not None:
            update_evt += on_update
        try:
            await asyncio.wait_for(ready.wait(), timeout=_SUB_WAIT_TIMEOUT_SEC)
        except asyncio.TimeoutError:
            log.info("Scanner preset %s returned %d rows at timeout", preset_id, len(scan_data))
        finally:
            if update_evt is not None:
                try:
                    update_evt -= on_update
                except Exception:
                    pass
            self._cancel_sub(preset_id)
        return list(scan_data)

    async def _fetch_raw_items(self, preset_id: ScannerPresetId, filters: ScannerHygieneFilters) -> list[Any]:
        loc = LOCATION_BY_CODE[DEFAULT_LOCATION_CODE]
        spec = _PRESET_SPECS[preset_id]
        req_sub = getattr(self._a._ib, "reqScannerSubscription", None)
        if not callable(req_sub):
            return []
        self._cancel_sub(preset_id)
        while len(self._active_subs) >= _MAX_ACTIVE_SUBS:
            self._cancel_sub(next(iter(self._active_subs)))
        sub_spec = ScannerSubscription(
            numberOfRows=min(50, max(25, filters.limit)),
            instrument=loc["instrument"], locationCode=loc["location"], scanCode=spec["scan_code"],
        )
        scan_data = req_sub(sub_spec, scannerSubscriptionFilterOptions=_build_filter_tags(preset_id, filters))
        self._active_subs[preset_id] = scan_data
        return await self._await_scan_data(preset_id, scan_data)

    def _filter_rows(self, raw_items: list[Any], filters: ScannerHygieneFilters) -> tuple[list[ScannerRow], int]:
        rows: list[ScannerRow] = []
        filtered_out = 0
        pool = getattr(self._a, "_quote_pool", None)
        for item in raw_items:
            details = getattr(item, "contractDetails", None)
            contract = getattr(details, "contract", None) or getattr(item, "contract", None)
            conid = int(getattr(contract, "conId", 0) or 0)
            quote = pool.get_warm(conid, max_age_sec=60.0) if (pool and conid > 0) else None
            row = _row_from_scan_item(item, quote)
            if row is None:
                continue
            if _passes_hygiene(row, filters):
                rows.append(row)
            else:
                filtered_out += 1
            if len(rows) >= filters.limit:
                break
        return rows, filtered_out

    async def run_preset(
        self, preset_id: ScannerPresetId, filters: ScannerHygieneFilters, *, force_refresh: bool = False,
    ) -> ScannerRunResponse:
        loc, spec = LOCATION_BY_CODE[DEFAULT_LOCATION_CODE], _PRESET_SPECS[preset_id]
        cache_key = f"{preset_id}:{filters.min_price:.2f}:{filters.limit}"
        now_mono, cached = time.monotonic(), False
        async with self._lock:
            entry = self._cache.get(cache_key)
            if not force_refresh and entry and (now_mono - entry[0]) < _SCAN_CACHE_TTL_SEC:
                raw_items, cached = entry[1], True
            elif not self._a.is_connected():
                return ScannerRunResponse(
                    preset_id=preset_id, label=spec["label"], scan_code=spec["scan_code"], location_code=loc["location"],
                    as_of=datetime.now(timezone.utc).isoformat(), cached=False, filtered_out_count=0, items=[],
                    note="Connect to TWS / IB Gateway to stream whole-market scanner results.",
                )
            else:
                wait = _MIN_IBKR_SCAN_INTERVAL_SEC - (time.monotonic() - self._last_ibkr_scan_mono)
                if wait > 0:
                    await asyncio.sleep(wait)
                raw_items = await self._fetch_raw_items(preset_id, filters)
                self._last_ibkr_scan_mono = time.monotonic()
                self._cache[cache_key] = (self._last_ibkr_scan_mono, raw_items)
        rows, filtered_out = self._filter_rows(raw_items, filters)
        return ScannerRunResponse(
            preset_id=preset_id, label=spec["label"], scan_code=spec["scan_code"], location_code=loc["location"],
            as_of=datetime.now(timezone.utc).isoformat(), cached=cached, filtered_out_count=filtered_out, items=rows,
        )
