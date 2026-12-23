"""Bounded discovery evidence evaluation and warm-only price reads."""
from __future__ import annotations

import asyncio
import math
import hashlib
import json
import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Callable
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from domain.bar_resampler import resample_daily_bars
from domain.discovery import average_dollar_volume, filter_eligibility, session_range_pct
from domain.sector_mapping import classify_contract_sector
from models.discovery import (
    CompactBar,
    Evidence,
    EvidenceBatch,
    EvidenceRequest,
    FilterMetrics,
    PriceBatch,
    PriceObservation,
    RowError,
)
from models.agent_comparison import SourceMembership
from models.market_scanner import ScannerHygieneFilters
from models.plan_engine import PlaybookSettings
from services.comparison_registry import (
    ComparisonRegistry,
    RowBatchProvenance,
    RowProvenance,
    extract_scope_guard,
    normalize_filter_scope,
)
from services.discovery_budget import DiscoveryBudgetExhausted, DiscoveryGenerationInvalidated
from services.ideas_chart import history_or_empty
from services.session_clock_cache import cached_session_bounds
from services.plan_analysis import assemble_analysis, completed_bars, recent_completed_sessions, session_bars

_ET_ZONE = ZoneInfo("America/New_York")
_MAX_EVIDENCE_CACHE = 150
_EVIDENCE_REFRESH_MARGIN = timedelta(seconds=25)
_BOOK_FRESH_SEC = 5.0
_DISCOVERY_TRADE_FRESH_SEC = 45.0
_CHART_BAR_LIMIT = 40
_DISCOVERY_QUOTE_OWNER = "discovery:evidence"
_VISIBLE_QUOTE_LIMIT = 5


def _rules_revision(settings: PlaybookSettings) -> str:
    payload = json.dumps(settings.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def _history_period(now: datetime) -> tuple[str, int | None]:
    local = now.astimezone(_ET_ZONE)
    bounds = cached_session_bounds(now)
    phase = "closed" if bounds and now >= bounds[1] else "prior"
    slot = int(now.timestamp() // 300) if bounds and bounds[0] <= now < bounds[1] else None
    return f"{local.date()}:{phase}", slot


def _completed_dollar_volume(daily, now: datetime) -> Decimal | None:
    if [bar["date"] for bar in daily[-20:]] != recent_completed_sessions(now, 20):
        return None
    return average_dollar_volume(daily, window=20)


def _below_broker_floor(sources: SourceMembership, filters: ScannerHygieneFilters, volume: Decimal | None) -> bool:
    return (sources.broker and not sources.watchlists and not sources.leaders
            and volume is not None and float(volume) < filters.min_avg_dollar_volume)


def _displayable(snap, stamp, now, max_age_sec: float = _BOOK_FRESH_SEC):
    price = getattr(snap, "last", None)
    return (
        getattr(snap, "market_data_type", None) in {"live", "delayed"}
        and stamp is not None and stamp.tzinfo is not None
        and 0 <= (now - stamp).total_seconds() < max_age_sec
        and isinstance(price, (float, int)) and math.isfinite(price) and price > 0
    )


def _compact_chart(daily: list[dict[str, Any]]) -> list[CompactBar]:
    bars: list[CompactBar] = []
    for row in daily[-_CHART_BAR_LIMIT:]:
        bars.append(CompactBar(
            session=str(row["date"]),
            open=round(float(row["o"]), 4),
            high=round(float(row["h"]), 4),
            low=round(float(row["l"]), 4),
            close=round(float(row["c"]), 4),
            volume=float(row["v"]) if row.get("v") is not None else None,
        ))
    return bars


def _price_obs_from_pool(
    conid: int,
    pool: Any,
    now_utc: datetime,
    *,
    max_age_sec: float = _BOOK_FRESH_SEC,
) -> PriceObservation:
    if pool is None or not hasattr(pool, "get_warm_with_meta"):
        return PriceObservation(conid=conid, state="missing")
    read = getattr(pool, "get_discovery_trade", pool.get_warm_with_meta)
    snap, observed_utc, is_stale = read(conid, max_age_sec=max_age_sec)
    if snap is None:
        return PriceObservation(conid=conid, state="missing")
    mdt = str(getattr(snap, "market_data_type", "unknown") or "unknown")
    received_iso = observed_utc.isoformat() if observed_utc else None
    valid_iso = (observed_utc + timedelta(seconds=max_age_sec)).isoformat() if observed_utc else None
    if is_stale or not _displayable(snap, observed_utc, now_utc, max_age_sec=max_age_sec):
        return PriceObservation(
            conid=conid,
            prior_close=getattr(snap, "close", None),
            received_at=received_iso,
            valid_until=valid_iso,
            market_data_type=mdt,
            state="stale" if is_stale or mdt in ("frozen", "delayed_frozen") else "missing",
        )
    state = mdt
    return PriceObservation(
        conid=conid,
        last=getattr(snap, "last", None),
        prior_close=getattr(snap, "close", None),
        high=getattr(snap, "high", None),
        low=getattr(snap, "low", None),
        volume=getattr(snap, "volume", None),
        received_at=received_iso,
        valid_until=valid_iso,
        market_data_type=mdt,
        state=state,
    )


class DiscoveryEvidenceService:
    """Evaluates bounded batches of candidate evidence and serves warm-only visible prices."""

    def __init__(
        self,
        adapter: Any,
        *,
        now_utc: Callable[[], datetime] | None = None,
        mono: Callable[[], float] = time.monotonic,
    ) -> None:
        self._a = adapter
        self._now_utc = now_utc or (lambda: datetime.now(timezone.utc))
        self._mono = mono
        self._cache: OrderedDict[tuple[Any, ...], Evidence] = OrderedDict()
        self._histories: OrderedDict[tuple, tuple] = OrderedDict()
        self._verified_stocks: OrderedDict[tuple[str, int], tuple[float, dict]] = OrderedDict()
        self._quote_turn = asyncio.Lock()
        self.comparisons = ComparisonRegistry(now_utc=self._now_utc, mono=self._mono)

    def reset(self) -> None:
        self._cache.clear()
        self._histories.clear()
        self._verified_stocks.clear()
        self.comparisons.reset()
        pool = getattr(self._a, "_quote_pool", None)
        if pool is not None and hasattr(pool, "release_discovery"):
            pool.release_discovery(_DISCOVERY_QUOTE_OWNER)

    def _active_connection_id(self) -> str | None:
        if not self._a.is_connected():
            return None
        cid = getattr(self._a, "_connection_id", None)
        return str(cid) if cid else None

    def _broker_members(self, connection_id: str, snapshot_id: str) -> tuple[ScannerHygieneFilters, dict[int, str]]:
        snap = self._a._market_scanner.get_snapshot(connection_id, snapshot_id)
        if snap is None:
            raise HTTPException(
                status_code=409,
                detail={"code": "snapshot_refresh_required", "message": "Scanner snapshot expired; refresh board."},
            )
        return snap.filters, {row.conid: row.symbol for row in snap.rows[:snap.filters.limit]}

    async def _resolve_allowed_universe(
        self,
        connection_id: str,
        snapshot_id: str | None,
        db: Any,
        rs: Any,
    ) -> tuple[dict[int, str], ScannerHygieneFilters, str | None, dict[int, float], dict[int, SourceMembership]]:
        allowed: dict[int, str] = {}
        ratings: dict[int, float] = {}
        broker_ids: set[int] = set()
        leader_ids: set[int] = set()
        filters = ScannerHygieneFilters()

        if snapshot_id:
            filters, allowed = self._broker_members(connection_id, snapshot_id)
            broker_ids.update(allowed)

        rs_snap = rs.get_snapshot() if rs is not None else None
        leader_rev = getattr(rs_snap, "source_revision", None) if rs_snap and rs_snap.status == "available" else None
        if rs_snap and rs_snap.status == "available":
            for item in rs_snap.items:
                if item.conid:
                    allowed.setdefault(item.conid, item.symbol)
                    leader_ids.add(item.conid)
                    if item.published_percentile is not None:
                        ratings[item.conid] = float(item.published_percentile)

        watchlist_ids = await self._watchlist_members(db, allowed)
        memberships = {
            cid: SourceMembership(
                broker=cid in broker_ids,
                leaders=cid in leader_ids,
                watchlists=cid in watchlist_ids,
            )
            for cid in allowed
        }
        return allowed, filters, leader_rev, ratings, memberships

    @staticmethod
    async def _watchlist_members(db, allowed: dict[int, str]) -> set[int]:
        memberships = set()
        if db is not None:
            for wl in await db.local_watchlists():
                for row in await db.local_watchlist_rows(wl["id"]):
                    cid = int(row["conid"])
                    if cid > 0:
                        allowed.setdefault(cid, str(row.get("symbol") or cid))
                        memberships.add(cid)
        return memberships

    def _put_cache(self, key: tuple[Any, ...], ev: Evidence) -> None:
        self._cache[key] = ev
        self._cache.move_to_end(key)
        while len(self._cache) > _MAX_EVIDENCE_CACHE:
            self._cache.popitem(last=False)

    async def _fetch_history_bounded(
        self,
        data: Any,
        conid: int,
        period: str,
        bar: str,
        *,
        include_earliest: bool = False,
    ) -> dict[str, Any]:
        budget = getattr(self._a, "_discovery_budget", None)
        key = f"hist:{conid}:{period}:{bar}:{int(include_earliest)}"

        async def _op() -> dict[str, Any]:
            return await history_or_empty(data, conid, period, bar, include_earliest=include_earliest)

        if budget is not None:
            return await budget.run(key, _op, is_history=True)
        return await _op()

    def _check_connection(self, connection_id):
        if connection_id != self._active_connection_id():
            raise DiscoveryGenerationInvalidated()

    async def _bars(self, data, conid, bar, now, connection_id, period_key):
        key = connection_id, conid, bar
        cached = self._histories.get(key)
        if cached and cached[0] == period_key and cached[1] > self._mono():
            self._histories.move_to_end(key)
            return cached[2], cached[3], cached[4]
        self._check_connection(connection_id)
        history = await self._fetch_history_bounded(
            data, conid, "2d" if bar == "5min" else "3y", bar, include_earliest=bar == "1d",
        )
        self._check_connection(connection_id)
        bars = session_bars(history, now) if bar == "5min" else completed_bars(history, now)
        weekly = []
        if bar == "1d":
            grouped = resample_daily_bars(bars, "1 week", now=now)
            weekly = completed_bars({"data": grouped}, now, weekly=True)
        coverage = history.get("coverage", {}).get("ath_status", "unknown")
        current = bars and (bar != "1d" or bars[-1]["date"] == recent_completed_sessions(now, 1)[-1])
        expiry = float("inf") if current else self._mono() + 60
        self._histories[key] = (period_key, expiry, bars, coverage, weekly)
        self._histories.move_to_end(key)
        while len(self._histories) > 3 * _MAX_EVIDENCE_CACHE:
            self._histories.popitem(last=False)
        return bars, coverage, weekly

    async def _quote_with_observed(
        self, conid, meta, connection_id, *, sample: bool = True,
    ) -> tuple[Any | None, datetime | None]:
        pool = getattr(self._a, "_quote_pool", None)
        if not pool:
            return None, None
        if sample and hasattr(pool, "sample_discovery_trade"):
            async with self._quote_turn:
                self._check_connection(connection_id)
                quote, observed, stale = await pool.sample_discovery_trade(
                    conid, meta, max_age_sec=_DISCOVERY_TRADE_FRESH_SEC,
                )
        elif hasattr(pool, "get_discovery_trade"):
            quote, observed, stale = pool.get_discovery_trade(conid, max_age_sec=_DISCOVERY_TRADE_FRESH_SEC)
        elif hasattr(pool, "get_warm_with_meta"):
            quote, observed, stale = pool.get_warm_with_meta(conid, max_age_sec=_DISCOVERY_TRADE_FRESH_SEC)
        else:
            quote = pool.get_warm(conid, max_age_sec=_DISCOVERY_TRADE_FRESH_SEC)
            observed, stale = getattr(quote, "received_at", None), False
        self._check_connection(connection_id)
        return (
            (quote, observed)
            if not stale and _displayable(quote, observed, self._now_utc(), max_age_sec=_DISCOVERY_TRADE_FRESH_SEC)
            else (None, None)
        )

    def _orb_spread_deadlines(
        self, quote: Any | None, observed: datetime | None, now: datetime
    ) -> tuple[datetime | None, float | None]:
        if (
            quote is None
            or observed is None
            or observed.tzinfo is None
            or not getattr(quote, "entry_data_eligible", False)
            or getattr(quote, "ask", None) is None
            or getattr(quote, "bid", None) is None
        ):
            return None, None
        book = getattr(quote, "received_at", None)
        if not isinstance(book, datetime) or book.tzinfo is None or book > now:
            return None, None
        observed = min(observed, book)
        age = (now - observed).total_seconds()
        if age < 0 or age >= _BOOK_FRESH_SEC:
            return None, None
        valid_utc = observed.astimezone(timezone.utc) + timedelta(seconds=_BOOK_FRESH_SEC)
        remaining = max(0.0, (valid_utc - now).total_seconds())
        return valid_utc, self._mono() + remaining

    async def _verified_contract(self, data, conid, fallback_symbol, connection_id):
        meta = await data.contract_info(conid) or {}
        self._check_connection(connection_id)
        symbol = str(meta.get("symbol") or "").upper()
        if (not symbol or symbol != fallback_symbol.upper() or meta.get("conid", conid) != conid
                or meta.get("secType", "STK") != "STK"):
            raise ValueError("Unverified discovery contract")
        if meta.get("secType") == "STK":
            key = (connection_id, conid)
            self._verified_stocks[key] = (self._mono() + 120, dict(meta))
            self._verified_stocks.move_to_end(key)
            if len(self._verified_stocks) > 150:
                self._verified_stocks.popitem(last=False)
        return symbol, meta

    @staticmethod
    def _enrich_sector_from_rs(meta: dict[str, Any], rs: Any, symbol: str) -> dict[str, Any]:
        if meta.get("sector_etf") or meta.get("sector_mapping_status") == "etf":
            return meta
        lookup = getattr(rs, "sector_for_symbol", None)
        rs_sector = lookup(symbol) if callable(lookup) else None
        if not rs_sector:
            return meta
        fallback = classify_contract_sector(None, None, None, fallback_sector=rs_sector)
        if not fallback.sector_etf:
            return meta
        enriched = dict(meta)
        enriched["sector_etf"] = fallback.sector_etf
        enriched["sector_etf_source"] = fallback.source
        enriched["sector_mapping_status"] = fallback.status
        return enriched

    async def _evaluate_one(
        self, conid, fallback_symbol, *, connection_id, filters, settings, rules_rev,
        leader_rev, rating, posture_val, data, now, sources, rs=None,
    ) -> tuple[Evidence, datetime | None, float | None]:
        self._check_connection(connection_id)
        period, slot = _history_period(now)
        symbol, meta = await self._verified_contract(data, conid, fallback_symbol, connection_id)
        meta = self._enrich_sector_from_rs(meta, rs, symbol)
        daily, ath, weekly = await self._bars(data, conid, "1d", now, connection_id, period)
        adv = _completed_dollar_volume(daily, now)
        excluded = _below_broker_floor(sources, filters, adv)
        intraday = []
        if not excluded and slot is not None and posture_val in settings.model_dump()["orb"]["postures"]:
            intraday, _, _ = await self._bars(data, conid, "5min", now, connection_id, (period, slot))
        quote, observed = await self._quote_with_observed(conid, meta, connection_id, sample=not excluded)
        spread = (quote.ask - quote.bid if quote and quote.entry_data_eligible
                  and quote.ask is not None and quote.bid is not None else None)
        key = (connection_id, conid, period, slot, rules_rev, posture_val, leader_rev, rating,
               meta.get("sector_etf"), symbol, excluded, spread)
        cached = self._cache.get(key)
        refresh_after = self._now_utc() + _EVIDENCE_REFRESH_MARGIN
        if cached and cached.valid_until and datetime.fromisoformat(cached.valid_until) > refresh_after:
            self._cache.move_to_end(key)
            orb_utc, orb_mono = self._orb_spread_deadlines(quote, observed, self._now_utc())
            return self._refresh_quote_overlay(cached, filters, quote), orb_utc, orb_mono
        analysis = assemble_analysis(conid, daily, weekly, intraday, ath_status=ath, posture=posture_val,
                                     rating=rating, params=settings.model_dump(), spread=spread, catalyst=None)
        ev_now = self._now_utc()
        ev = self._build_evidence(conid=conid, symbol=symbol, meta=meta, rating=rating, analysis=analysis,
                                 daily=daily, intraday=intraday, adv_20d=adv, quote=quote, filters=filters, now=ev_now)
        self._put_cache(key, ev)
        orb_utc, orb_mono = self._orb_spread_deadlines(quote, observed, ev_now)
        return ev, orb_utc, orb_mono

    def _build_evidence(
        self,
        *,
        conid: int,
        symbol: str,
        meta: dict[str, Any],
        rating: float | None,
        analysis: dict[str, Any],
        daily: list[dict[str, Any]],
        intraday: list[dict[str, Any]],
        adv_20d: Decimal | None,
        quote: Any | None,
        filters: ScannerHygieneFilters,
        now: datetime,
    ) -> Evidence:
        last_px = getattr(quote, "last", None) if quote is not None else None
        high_px = getattr(quote, "high", None) if quote is not None else None
        low_px = getattr(quote, "low", None) if quote is not None else None
        vol = getattr(quote, "volume", None) if quote is not None else None
        rng_pct = session_range_pct(high_px, low_px, last_px)
        sess_dv = round(float(last_px) * float(vol), 2) if last_px and vol is not None else None

        decision = filter_eligibility(
            FilterMetrics(last_price=last_px, avg_dollar_volume_20d=adv_20d, range_pct=rng_pct),
            filters,
        )
        missing: list[str] = []
        if not daily:
            missing.append("daily_history")
        if adv_20d is None:
            missing.append("avg_dollar_volume_20d")
        if last_px is None:
            missing.append("quote")
        if not meta.get("sector_etf") and meta.get("sector_mapping_status") != "etf":
            missing.append("sector_mapping")

        quality = "missing" if not daily else ("partial" if missing else "complete")
        daily_as_of = daily[-1]["date"] if daily else None
        intraday_as_of = (
            datetime.fromtimestamp(intraday[-1]["t"] / 1000, timezone.utc).isoformat()
            if intraday
            else None
        )
        return Evidence(
            conid=conid,
            symbol=symbol,
            sector_etf=meta.get("sector_etf"),
            sector_source=meta.get("sector_etf_source"),
            sector_mapping_status=meta.get("sector_mapping_status"),
            rs_percentile=rating,
            analysis=analysis,
            daily_as_of=daily_as_of,
            intraday_as_of=intraday_as_of,
            valid_until=(now + timedelta(seconds=60)).isoformat(),
            avg_dollar_volume_20d=float(adv_20d) if adv_20d is not None else None,
            range_pct=rng_pct,
            session_dollar_volume=sess_dv,
            filter_state=decision.state,
            filter_reasons=decision.reasons,
            chart=_compact_chart(daily),
            quality=quality,
            missing=missing,
        )

    def _refresh_quote_overlay(self, ev: Evidence, filters: ScannerHygieneFilters, quote) -> Evidence:
        last_px = getattr(quote, "last", None)
        rng_pct = session_range_pct(getattr(quote, "high", None), getattr(quote, "low", None), last_px)
        vol = getattr(quote, "volume", None)
        sess_dv = round(float(last_px) * float(vol), 2) if last_px and vol is not None else None
        adv_dec = Decimal(str(ev.avg_dollar_volume_20d)) if ev.avg_dollar_volume_20d is not None else None
        decision = filter_eligibility(
            FilterMetrics(last_price=last_px, avg_dollar_volume_20d=adv_dec, range_pct=rng_pct),
            filters,
        )
        missing = [m for m in ev.missing if m != "quote"]
        if last_px is None:
            missing.append("quote")
        return ev.model_copy(update={
            "range_pct": rng_pct,
            "session_dollar_volume": sess_dv,
            "filter_state": decision.state,
            "filter_reasons": decision.reasons,
            "missing": missing,
            "quality": "missing" if not ev.chart else ("partial" if missing else "complete"),
        })

    async def evaluate(
        self,
        request: EvidenceRequest,
        *,
        data: Any,
        rs: Any,
        assessment: Any,
        db: Any,
    ) -> EvidenceBatch:
        active_cid = self._active_connection_id()
        if active_cid is None or active_cid != request.connection_id:
            raise HTTPException(
                status_code=409,
                detail={"code": "connection_changed", "message": "Broker connection changed; refresh board."},
            )
        ticket = self.comparisons.begin(extract_scope_guard(self._a))
        allowed, filters, leader_rev, ratings, memberships = await self._resolve_allowed_universe(
            request.connection_id, request.snapshot_id, db, rs
        )
        now = self._now_utc()
        session_date = now.astimezone(_ET_ZONE).date().isoformat()
        raw_settings = await db.get_setting("orbit.engine.playbooks") if db is not None else None
        settings = PlaybookSettings.model_validate_json(raw_settings) if raw_settings else PlaybookSettings()
        rules_rev = _rules_revision(settings)
        posture_obj = await assessment.get_assessment() if assessment is not None else None
        posture_val = getattr(posture_obj, "posture", None)
        assessment_session = getattr(posture_obj, "evidence_session", None)
        filter_scope = normalize_filter_scope(filters) if request.snapshot_id else None

        items, errors, row_provenance = await self._evaluate_rows(
            request, allowed, ratings, memberships, filter_scope, filters=filters, settings=settings,
            rules_rev=rules_rev, leader_rev=leader_rev, posture_val=posture_val, data=data, now=now, rs=rs,
        )
        if self._active_connection_id() != request.connection_id:
            raise HTTPException(status_code=409, detail={"code": "connection_changed"})
        batch = EvidenceBatch(
            connection_id=request.connection_id, snapshot_id=request.snapshot_id, checked_at=self._now_utc().isoformat(),
            session_date=session_date, posture=posture_val, rules_revision=rules_rev, leader_revision=leader_rev,
            items=items, errors=errors,
        )
        return self._publish_rows(ticket, batch, assessment_session, row_provenance)

    async def _evaluate_rows(self, request, allowed, ratings, memberships, filter_scope, **inputs):
        items: list[Evidence] = []
        errors: list[RowError] = []
        row_provenance: dict[int, RowProvenance] = {}
        for conid in request.conids:
            if conid not in allowed:
                errors.append(RowError(conid=conid, code="not_in_universe"))
                continue
            try:
                ev, orb_utc, orb_mono = await self._evaluate_one(
                    conid, allowed[conid], connection_id=request.connection_id, rating=ratings.get(conid),
                    sources=memberships[conid], **inputs,
                )
                items.append(ev)
                row_provenance[conid] = RowProvenance(
                    sources=memberships[conid],
                    filter_scope=filter_scope if memberships[conid].broker else None,
                    orb_spread_valid_until_utc=orb_utc,
                    orb_spread_valid_until_mono=orb_mono,
                )
            except DiscoveryBudgetExhausted as exc:
                errors.append(RowError(conid=conid, code=exc.code, retry_after_ms=exc.retry_after_ms))
            except DiscoveryGenerationInvalidated:
                raise HTTPException(
                    status_code=409,
                    detail={"code": "connection_changed", "message": "Broker connection changed; refresh board."},
                ) from None
            except Exception:
                errors.append(RowError(conid=conid, code="evaluation_unavailable"))
        return items, errors, row_provenance

    def _publish_rows(self, ticket, batch: EvidenceBatch, assessment_session, row_provenance) -> EvidenceBatch:
        try:
            if self.comparisons.accepts(ticket, extract_scope_guard(self._a)):
                return self.comparisons.record_rows(
                    ticket,
                    batch,
                    RowBatchProvenance(assessment_session=assessment_session, rows_by_conid=row_provenance),
                )
        except Exception:
            self.comparisons.reject(ticket)
        return batch

    def visible_prices(self, conids: list[int], connection_id: str) -> PriceBatch:
        pool = getattr(self._a, "_quote_pool", None)
        if connection_id == self._active_connection_id() and pool is not None:
            now = self._mono()
            visible = {}
            for cid in conids[:_VISIBLE_QUOTE_LIMIT]:
                record = self._verified_stocks.get((connection_id, cid))
                if record and record[0] > now:
                    visible[cid] = record[1]
            pool.prioritize_visible_quotes(visible, _DISCOVERY_QUOTE_OWNER)
        return self.prices(conids, connection_id)

    def prices(self, conids: list[int], connection_id: str | None) -> PriceBatch:
        now = self._now_utc()
        active_cid = self._active_connection_id()
        if active_cid is None or (connection_id is not None and active_cid != connection_id):
            return PriceBatch(
                connection_id=None,
                served_at=now.isoformat(),
                items=[PriceObservation(conid=cid, state="missing") for cid in conids],
            )
        pool = getattr(self._a, "_quote_pool", None)
        if pool and hasattr(pool, "renew_discovery"):
            for conid in conids:
                pool.renew_discovery(conid)
        return PriceBatch(
            connection_id=active_cid,
            served_at=now.isoformat(),
            items=[_price_obs_from_pool(cid, pool, now, max_age_sec=_DISCOVERY_TRADE_FRESH_SEC) for cid in conids],
        )
