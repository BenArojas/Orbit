"""Streaming <1s price & VWAP alert engine backed by Track 1's TwsQuotePool."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from domain.alert_conditions import _passes

log = logging.getLogger("services.stream_alert_engine")

_STREAM_INDICATORS = frozenset({"close", "vwap"})
_PIN_OWNER = "stream_alerts"


def is_stream_eligible_rule(rule: dict[str, Any]) -> bool:
    """True when a rule is single-stock and uses only price-level or VWAP conditions."""
    if not rule.get("enabled", True):
        return False
    if rule.get("conid") is None or rule.get("watchlist_name"):
        return False
    conditions = rule.get("conditions") or []
    if not conditions:
        return False
    return all(str(c.get("indicator", "")).lower() in _STREAM_INDICATORS for c in conditions)


def _tick_price(snapshot: Any) -> float | None:
    last = getattr(snapshot, "last", None)
    if last is not None:
        return float(last)
    bid, ask = getattr(snapshot, "bid", None), getattr(snapshot, "ask", None)
    if bid is not None and ask is not None:
        return (float(bid) + float(ask)) / 2.0
    close = getattr(snapshot, "close", None)
    return float(close) if close is not None else None


class StreamAlertEngine:
    """Evaluates eligible price-level and VWAP alerts on live TwsQuotePool ticks (<1s)."""

    def __init__(self, adapter: Any, db: Any, scanner: Any) -> None:
        self._adapter = adapter
        self._db = db
        self._scanner = scanner
        self._tasks: dict[int, asyncio.Task] = {}
        self._rules_by_conid: dict[int, list[dict[str, Any]]] = {}
        self._prev_scalars: dict[tuple[int, str], float] = {}
        self._vwap_accum: dict[int, tuple[float, float, float]] = {}  # (pv_sum, vol_sum, last_vol)
        self._cleared_rules: set[tuple[int, int, int]] = set()
        self._stop_event = asyncio.Event()
        self._sync_task: asyncio.Task | None = None

    def active_rule_ids(self) -> set[int]:
        return {
            int(r["id"])
            for conid, rules in self._rules_by_conid.items()
            if conid in self._tasks and not self._tasks[conid].done()
            for r in rules
        }

    def status(self) -> dict[str, Any]:
        return {
            "active_conids": len(self._tasks),
            "stream_rule_count": len(self.active_rule_ids()),
            "running": bool(self._sync_task and not self._sync_task.done()),
        }

    def start(self) -> None:
        if self._sync_task and not self._sync_task.done():
            return
        self._stop_event.clear()
        self._sync_task = asyncio.create_task(self._sync_loop(), name="orbit-stream-alerts")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._sync_task and not self._sync_task.done():
            self._sync_task.cancel()
            try:
                await self._sync_task
            except asyncio.CancelledError:
                pass
        for conid in list(self._tasks.keys()):
            await self._stop_conid_stream(conid)

    async def refresh_rules(self) -> None:
        rules = await self._db.get_trigger_rules(enabled_only=True)
        grouped: dict[int, list[dict[str, Any]]] = {}
        for rule in rules:
            if is_stream_eligible_rule(rule):
                grouped.setdefault(int(rule["conid"]), []).append(rule)
        self._rules_by_conid = grouped
        active_keys = {
            (int(r["id"]), int(r.get("revision", 1)), int(conid))
            for conid, conid_rules in grouped.items()
            for r in conid_rules
        }
        self._cleared_rules.intersection_update(active_keys)

        pool = getattr(self._adapter, "_quote_pool", None)
        if pool is None or not self._adapter.is_connected():
            for conid in list(self._tasks.keys()):
                await self._stop_conid_stream(conid)
            return

        for conid in list(self._tasks.keys()):
            if conid not in grouped:
                await self._stop_conid_stream(conid)
        for conid in grouped:
            if conid not in self._tasks or self._tasks[conid].done():
                pool.pin(conid, owner=_PIN_OWNER)
                self._tasks[conid] = asyncio.create_task(
                    self._consume_conid(conid),
                    name=f"stream-alert-{conid}",
                )

    def _clear_conid_state(self, conid: int) -> None:
        for key in [k for k in self._prev_scalars if k[0] == conid]:
            del self._prev_scalars[key]
        self._vwap_accum.pop(conid, None)
        self._cleared_rules = {k for k in self._cleared_rules if k[2] != conid}

    async def _stop_conid_stream(self, conid: int) -> None:
        task = self._tasks.pop(conid, None)
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._clear_conid_state(conid)
        pool = getattr(self._adapter, "_quote_pool", None)
        if pool is not None:
            pool.unpin(conid, owner=_PIN_OWNER)

    async def _sync_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await self.refresh_rules()
            except Exception as exc:
                log.debug("StreamAlertEngine sync error: %s", exc)
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                pass

    def _update_vwap(self, conid: int, price: float, volume: float | None) -> float:
        pv_sum, vol_sum, last_vol = self._vwap_accum.get(conid, (0.0, 0.0, 0.0))
        if volume is not None:
            if volume < last_vol:
                pv_sum, vol_sum, last_vol = price * volume, volume, volume
                self._vwap_accum[conid] = (pv_sum, vol_sum, last_vol)
            elif volume > last_vol:
                delta_v = volume - last_vol
                pv_sum += price * delta_v
                vol_sum += delta_v
                last_vol = volume
                self._vwap_accum[conid] = (pv_sum, vol_sum, last_vol)
        return (pv_sum / vol_sum) if vol_sum > 0 else price

    async def evaluate_tick(self, conid: int, snapshot: Any) -> int:
        """Evaluate all stream-eligible rules for `conid` against one quote snapshot."""
        price = _tick_price(snapshot)
        if price is None:
            return 0
        vol = getattr(snapshot, "volume", None)
        vwap = self._update_vwap(conid, price, float(vol) if vol is not None else None)
        scalars = {"close": price, "vwap": price - vwap}

        fired = 0
        for rule in list(self._rules_by_conid.get(conid, [])):
            if await self._evaluate_rule_tick(rule, conid, scalars):
                fired += 1

        for key, val in scalars.items():
            self._prev_scalars[(conid, key)] = val
        return fired

    async def _clear_match_if_needed(self, rule: dict[str, Any], match_key: tuple[int, int, int]) -> None:
        if rule.get("ibkr_mirror_target") or not hasattr(self._db, "clear_trigger_match"):
            return
        if match_key in self._cleared_rules:
            return
        await self._db.clear_trigger_match(*match_key)
        self._cleared_rules.add(match_key)

    async def _evaluate_rule_tick(self, rule: dict[str, Any], conid: int, scalars: dict[str, float]) -> bool:
        match_key = (int(rule["id"]), int(rule.get("revision", 1)), conid)
        values: list[dict[str, Any]] = []
        for cond in rule.get("conditions", []):
            ind = str(cond["indicator"]).lower()
            actual = scalars.get(ind)
            if actual is None:
                return False
            prev = self._prev_scalars.get((conid, ind))
            if not _passes(cond["condition"], actual, cond.get("threshold"), prev):
                await self._clear_match_if_needed(rule, match_key)
                return False
            values.append({
                "indicator": ind,
                "condition": cond["condition"],
                "threshold": cond.get("threshold"),
                "actual_value": round(actual, 4),
            })
        self._cleared_rules.discard(match_key)
        target = {"conid": conid, "symbol": rule.get("symbol") or str(conid)}
        return await self._scanner._record_hit(rule, target, values)

    async def _consume_conid(self, conid: int) -> None:
        pool = self._adapter._quote_pool
        try:
            async for pooled in pool.subscribe_ticks(conid):
                if self._stop_event.is_set():
                    break
                await self.evaluate_tick(conid, pooled.snapshot)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.debug("StreamAlertEngine consumer stopped for %s: %s", conid, exc)
