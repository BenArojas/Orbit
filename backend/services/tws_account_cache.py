"""Persistent push-based IBKR account summary cache with per-tag freshness tracking."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

from services.tws_account_scope import verify_trading_identity
from services.tws_errors import TwsPlaceOrderGuardError

_ACCOUNT_TAGS = "BuyingPower,AvailableFunds,TotalCashValue,NetLiquidation"
_ACCOUNT_TAG_SET = frozenset(_ACCOUNT_TAGS.split(","))


@dataclass(frozen=True)
class CachedAccountSnapshot:
    account: str
    summary: dict[str, dict[str, str | None]]
    summary_freshness: Literal["fresh", "unknown"]
    received_at: datetime


class TwsAccountCache:
    """Keeps one reqAccountSummary stream open per connection with per-tag timestamps."""

    def __init__(self, adapter) -> None:
        self._a = adapter
        self._account: str | None = None
        self._req_id: int | None = None
        self._handler = None
        self._values: dict[str, dict[str, str | None]] = {}
        self._tag_observed_at: dict[str, datetime] = {}
        self._stale_since: datetime | None = None
        self._ready = asyncio.Event()
        self._refresh_lock = asyncio.Lock()

    async def start(self, account: str) -> None:
        self.stop()
        if (
            not self._a._ib.isConnected()
            or getattr(self._a._ib, "client", None) is None
            or getattr(self._a._ib, "accountSummaryEvent", None) is None
        ):
            return
        self._account = account
        self._values = {}
        self._tag_observed_at = {}
        self._stale_since = None
        self._ready = asyncio.Event()

        def _on_summary(row) -> None:
            if row.account == self._account and row.tag in _ACCOUNT_TAG_SET:
                now = datetime.now(timezone.utc)
                self._values[row.tag] = {"value": row.value, "currency": row.currency or None}
                self._tag_observed_at[row.tag] = now
                if row.tag == "BuyingPower":
                    self._ready.set()

        self._handler = _on_summary
        self._req_id = self._a._ib.client.getReqId()
        self._a._ib.accountSummaryEvent += _on_summary
        self._a._ib.client.reqAccountSummary(self._req_id, "All", _ACCOUNT_TAGS)

    def mark_stale(self) -> None:
        self._stale_since = datetime.now(timezone.utc)
        self._tag_observed_at.pop("BuyingPower", None)

    def _warm_payload(self, account: str, max_age_sec: float) -> dict | None:
        if self._account != account or "BuyingPower" not in self._values:
            return None
        bp_at = self._tag_observed_at.get("BuyingPower")
        if bp_at is None:
            return None
        if self._stale_since is not None and bp_at < self._stale_since:
            return None
        age = (datetime.now(timezone.utc) - bp_at).total_seconds()
        if not 0 <= age <= max_age_sec:
            return None
        return {
            "summary": {k: dict(v) for k, v in self._values.items()},
            "summary_freshness": "fresh",
            "received_at": bp_at.isoformat(),
        }

    async def _one_shot_refresh(self, account: str) -> dict:
        values: dict[str, dict[str, str | None]] = {}

        def _observed(row) -> None:
            if row.account == account and row.tag in _ACCOUNT_TAG_SET:
                values[row.tag] = {"value": row.value, "currency": row.currency or None}

        req_id = self._a._ib.client.getReqId()
        future = self._a._ib.wrapper.startReq(req_id)
        self._a._ib.accountSummaryEvent += _observed
        try:
            self._a._ib.client.reqAccountSummary(req_id, "All", _ACCOUNT_TAGS)
            await self._a._await_data(future)
            if verify_trading_identity(self._a) != account:
                raise TwsPlaceOrderGuardError("account_changed")
            now = datetime.now(timezone.utc)
            if values:
                self._account = account
                for k, v in values.items():
                    self._values[k] = dict(v)
                    self._tag_observed_at[k] = now
                if "BuyingPower" in values:
                    self._stale_since = None
            return {
                "summary": values,
                "summary_freshness": "fresh" if values else "unknown",
                "received_at": now.isoformat(),
            }
        finally:
            self._a._ib.accountSummaryEvent -= _observed
            try:
                self._a._ib.client.cancelAccountSummary(req_id)
            finally:
                self._a._ib.wrapper._endReq(req_id)

    async def get_snapshot(self, *, max_age_sec: float = 5.0) -> dict:
        account = verify_trading_identity(self._a)
        warm = self._warm_payload(account, max_age_sec)
        if warm is not None:
            return warm
        async with self._refresh_lock:
            warm = self._warm_payload(account, max_age_sec)
            if warm is not None:
                return warm
            if self._account == account and self._req_id is not None and not self._ready.is_set() and self._stale_since is None:
                try:
                    await asyncio.wait_for(self._ready.wait(), timeout=0.5)
                    warm = self._warm_payload(account, max_age_sec)
                    if warm is not None:
                        return warm
                except asyncio.TimeoutError:
                    pass
            return await self._one_shot_refresh(account)

    def stop(self) -> None:
        if self._handler is not None:
            try:
                self._a._ib.accountSummaryEvent -= self._handler
            except Exception:
                pass
            self._handler = None
        if self._req_id is not None and self._a._ib.isConnected():
            try:
                self._a._ib.client.cancelAccountSummary(self._req_id)
            except Exception:
                pass
        self._req_id = None
        self._account = None
        self._values = {}
        self._tag_observed_at = {}
        self._stale_since = None
