"""Fred's published RS snapshot, validated and resolved for Parallax."""

from __future__ import annotations

import asyncio
import csv
import datetime as dt
import io
import json
import logging
import math
import os
import re
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx

from domain.rs_source import (
    REQUIRED_COLUMNS,
    compute_universe_rs,
    content_revision,
    parse_rs_csv as _parse_csv,
    parse_utc_timestamp as _parse_time,
    qualifies_leader_row as _qualifies,
    validate_custom_rs_url,
)
from exceptions import IBKRAuthError, IBKRError
from models.rs import RSItem, RSLeadersResponse, RSLeadersSourceResponse, RSRatingItem, RSRatingsResponse, RSSourceKind
from services.rs_cache import CachedRSState, SCHEMA_VERSION, load_rs_cache, persist_rs_cache
from services.tws_data import TwsDataService
from services.instrument_identity import InstrumentIdentityService

log = logging.getLogger("parallax.services.rs_leaders")

SOURCE = "Fred6725"
OUTPUT_PATH = "output/rs_stocks.csv"
COMMIT_URL = "https://api.github.com/repos/Fred6725/rs-log/commits"
RAW_URL = "https://raw.githubusercontent.com/Fred6725/rs-log/{revision}/output/rs_stocks.csv"
STALE_AFTER = dt.timedelta(days=4)
AUTO_PUBLISHED_AGE = dt.timedelta(days=1)
AUTO_CHECK_INTERVAL = dt.timedelta(hours=6)
FAILED_CHECK_INTERVAL = dt.timedelta(minutes=15)
SOURCE_TIMEOUT_SECONDS = 10.0
MAX_LEADERS = 30
MAX_RESOLUTION_ATTEMPTS = 120
RESOLUTION_ISSUE_PREFIX = "IBKR could not uniquely verify US listings for: "
US_LISTING_EXCHANGES = {
    "AMEX", "ARCA", "BATS", "CBOE", "IEX", "NASDAQ", "NYSE",
    "NYSE AMERICAN", "NYSE ARCA", "NYSE CHICAGO", "NYSE NATIONAL",
}


@dataclass
class _RefreshFlight:
    task: asyncio.Task[Any]
    callers: int = 0


def _utc_now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _security_types(row: dict[str, Any]) -> set[str]:
    types: set[str] = set()
    sec_type = row.get("secType") or row.get("sec_type")
    if isinstance(sec_type, str) and sec_type:
        types.add(sec_type.upper())
    for section in row.get("sections") or []:
        if isinstance(section, dict) and isinstance(section.get("secType"), str):
            types.add(section["secType"].upper())
    return types


def _is_verified_us_stock(contract: Any, conid: int, symbol: str) -> bool | None:
    if not isinstance(contract, dict):
        return None
    try:
        actual_conid = int(contract.get("conid"))
    except (TypeError, ValueError):
        return None
    actual_symbol = str(contract.get("ticker") or "").strip().upper()
    instrument_type = str(contract.get("assetClass") or "").strip().upper()
    exchange = str(contract.get("listingExchange") or "").strip().upper()
    if contract.get("source") == "tws":
        return (
            actual_conid == conid and actual_symbol == symbol.upper()
            and instrument_type == "STK" and contract.get("currency") == "USD"
            and exchange in US_LISTING_EXCHANGES
        )
    country = str(contract.get("countryCode") or "").strip().upper()
    currency = str(contract.get("currency") or "").strip().upper()
    is_us = contract.get("isUS")
    if not actual_symbol or not instrument_type or not exchange or not country or not currency or not isinstance(is_us, bool):
        return None
    if actual_conid != conid or actual_symbol != symbol.upper() or instrument_type != "STK":
        return False
    return country == "US" and is_us and currency == "USD" and exchange in US_LISTING_EXCHANGES


def _definitions_by_conid(definitions: Any) -> dict[int, dict[str, Any]]:
    result = {}
    for definition in definitions if isinstance(definitions, list) else []:
        if not isinstance(definition, dict):
            continue
        try:
            conid = int(definition.get("conid"))
        except (TypeError, ValueError):
            continue
        result[conid] = definition
    return result


class RSLeadersService:
    """Fetches pinned published output and caches public ranking data only."""

    def __init__(
        self,
        ibkr: TwsDataService,
        identity: InstrumentIdentityService,
        *,
        db: Any = None,
        cache_path: Path | None = None,
        now: Any = _utc_now,
    ) -> None:
        self.ibkr = ibkr
        self.identity = identity
        self._db = db
        self.cache_path = cache_path or Path.home() / ".parallax" / "rs_snapshot_v2.json"
        self._now = now
        self._snapshot: RSLeadersResponse | None = None
        self._records: list[dict[str, Any]] = []
        self._sector_by_symbol: dict[str, str] = {}
        self._source_name: str = SOURCE
        self._source_kind: RSSourceKind = "published"
        self._source_revision: str | None = None
        self._source_published_at: dt.datetime | None = None
        self._source_fetched_at: dt.datetime | None = None
        self._source_checked_at: dt.datetime | None = None
        self._source_issue: str | None = None
        self._loaded = False
        self._flights: dict[str, _RefreshFlight] = {}

    def _set_records(self, records: list[dict[str, Any]]) -> None:
        self._records = records
        self._sector_by_symbol = {
            row["symbol"]: row["sector"]
            for row in records
            if row.get("symbol") and row.get("sector")
        }

    def sector_for_symbol(self, symbol: str) -> str | None:
        """Return the cached RS catalog sector string for a symbol, if available."""
        self._load_cache()
        return self._sector_by_symbol.get(symbol.strip().upper())

    def get_snapshot(self) -> RSLeadersResponse:
        self._load_cache()
        if self._records and (self._snapshot is None or self._snapshot.source_revision != self._source_revision):
            message = self._source_issue or "Verifying US listings for the saved published ranking."
            if self._snapshot is not None and self._snapshot.items:
                snapshot = self._with_current_freshness(self._snapshot)
                return snapshot.model_copy(update={
                    "status": "stale" if self._source_issue else "verifying",
                    "issues": list(dict.fromkeys([*snapshot.issues, message])),
                })
            return RSLeadersResponse(
                status="verifying", source_name=self._source_name, source_kind=self._source_kind,
                source_revision=self._source_revision,
                source_published_at=self._source_published_at,
                fetched_at=self._source_fetched_at, checked_at=self._source_checked_at,
                freshness=self._freshness(self._source_published_at, self._now().astimezone(dt.UTC)) if self._source_published_at else "unknown",
                eligible_count=sum(_qualifies(row) for row in self._records),
                issues=[message],
            )
        if self._snapshot is None:
            return RSLeadersResponse(
                status="unavailable", source_name=self._source_name, source_kind=self._source_kind,
                freshness="unknown",
                checked_at=self._source_checked_at,
                issues=[self._source_issue or "No saved Fred RS snapshot is available."],
            )
        return self._with_current_freshness(self._snapshot)

    async def refresh(self, *, automatic: bool = False) -> RSLeadersResponse:
        self._load_cache()
        if automatic and not self._auto_check_due():
            if self._needs_resolution():
                return await self.resolve_leaders()
            return self.get_snapshot()
        return await self._run_shared("refresh", self._refresh)

    def _needs_resolution(self) -> bool:
        return (
            bool(self._records)
            and not self._source_issue
            and (self._snapshot is None or self._snapshot.source_revision != self._source_revision)
        )

    def _auto_check_due(self) -> bool:
        now = self._now().astimezone(dt.UTC)
        interval = FAILED_CHECK_INTERVAL if self._source_issue else AUTO_CHECK_INTERVAL
        if self._source_checked_at is not None and now - self._source_checked_at < interval:
            return False
        snapshot = self._snapshot
        if snapshot is None or snapshot.source_revision != self._source_revision or self._source_issue:
            return True
        return self._source_published_at is None or now - self._source_published_at >= AUTO_PUBLISHED_AGE

    async def _refresh(self) -> RSLeadersResponse:
        source = await self.refresh_source()
        if source.issues:
            return self.get_snapshot()
        snapshot = self._snapshot
        if (
            snapshot is not None and snapshot.source_revision == source.source_revision
            and len(snapshot.items) >= min(MAX_LEADERS, snapshot.eligible_count)
        ):
            return self.get_snapshot()
        return await self.resolve_leaders()

    async def refresh_source(self) -> RSLeadersSourceResponse:
        self._load_cache()
        return await self._run_shared("source", self._refresh_source)

    async def resolve_leaders(self) -> RSLeadersResponse:
        self._load_cache()
        return await self._run_shared("resolution", self._resolve_leaders)

    async def _run_shared(self, key: str, operation: Callable[[], Awaitable[Any]]) -> Any:
        flight = self._flights.get(key)
        if flight is None or flight.task.done():
            task = asyncio.create_task(operation())
            flight = _RefreshFlight(task)
            self._flights[key] = flight
            task.add_done_callback(lambda completed, name=key, current=flight: self._finish_refresh(name, current, completed))
        flight.callers += 1
        try:
            return await asyncio.shield(flight.task)
        finally:
            flight.callers -= 1
            if flight.callers == 0 and self._flights.get(key) is flight:
                self._flights.pop(key, None)
                if not flight.task.done():
                    flight.task.cancel()

    async def ratings(self, identities: list[dict[str, Any]], conids: list[int]) -> RSRatingsResponse:
        self._load_cache()
        by_symbol = {row["symbol"]: row for row in self._records}
        identity_by_conid = {int(row["conid"]): row for row in identities}
        snapshot = self.get_snapshot()
        source_available = bool(self._records) and self._source_revision is not None
        source_freshness = self._freshness(self._source_published_at, self._now().astimezone(dt.UTC)) if self._source_published_at else "unknown"
        source_status = "unavailable" if not source_available else "stale" if source_freshness == "stale" or self._source_issue else "available"
        items: list[RSRatingItem] = []
        stock_conids = tuple(sorted({
            conid for conid in conids
            if (identity := identity_by_conid.get(conid))
            and str(identity.get("symbol", "")).strip()
            and str(identity.get("sec_type", "")).upper() == "STK"
        }))
        definitions_by_conid: dict[int, dict[str, Any]] = {}
        if stock_conids:
            try:
                definitions_by_conid = _definitions_by_conid(
                    await self.ibkr.security_definitions(stock_conids)
                )
                missing = tuple(
                    conid for conid in stock_conids
                    if _is_verified_us_stock(
                        definitions_by_conid.get(conid), conid,
                        str(identity_by_conid[conid].get("symbol", "")).strip().upper(),
                    ) is None
                )
                if missing:
                    definitions_by_conid.update(_definitions_by_conid(
                        await self.ibkr.security_definitions_fresh(missing)
                    ))
            except IBKRAuthError:
                raise
            except IBKRError as exc:
                log.warning("Could not verify US stock listings for ratings: %s", exc)
        for conid in conids:
            identity = identity_by_conid.get(conid)
            symbol = str(identity.get("symbol", "")).strip().upper() if identity else ""
            sec_type = str(identity.get("sec_type", "")).upper() if identity else ""
            verified = bool(
                identity and symbol and sec_type == "STK"
                and _is_verified_us_stock(definitions_by_conid.get(conid), conid, symbol) is True
            )
            record = by_symbol.get(symbol) if verified else None
            items.append(RSRatingItem(
                conid=conid,
                symbol=symbol or None,
                status=("unverified" if not verified else "rated" if record else "not_published" if source_available else "source_unavailable"),
                sector=record["sector"] if record else None,
                raw_strength=record["raw_strength"] if record else None,
                published_percentile=record["published_percentile"] if record else None,
                source_price=record["source_price"] if record else None,
                avg_volume_50=record["avg_volume_50"] if record else None,
            ))
        return RSRatingsResponse(
            status=source_status,
            source_name=self._source_name,
            source_kind=self._source_kind,
            source_revision=self._source_revision or snapshot.source_revision,
            source_published_at=self._source_published_at or snapshot.source_published_at,
            evidence_session=None,
            freshness=source_freshness,
            items=items,
        )

    async def import_csv(self, csv_text: str, *, source_label: str = "Manual CSV") -> RSLeadersResponse:
        """Validate, store, and resolve leaders from a user-provided RS CSV."""
        self._load_cache()
        records = _parse_csv(csv_text)
        now = self._now().astimezone(dt.UTC)
        self._set_records(records)
        self._source_name = source_label.strip() or "Manual CSV"
        self._source_kind = "manual_csv"
        self._source_revision = content_revision(csv_text)
        self._source_published_at = now
        self._source_fetched_at = now
        self._source_checked_at = now
        self._source_issue = None
        self._persist_cache()
        return await self.resolve_leaders()

    def _build_local_snapshot(self, computed: list[dict[str, Any]], now: dt.datetime) -> RSLeadersResponse:
        eligible = [row for row in computed if _qualifies(row)]
        selected = [
            RSItem(
                conid=row["conid"], symbol=row["symbol"], company_name=row.get("company_name"),
                sector=row.get("sector"), raw_strength=row["raw_strength"],
                published_percentile=row["published_percentile"], source_price=row["source_price"],
                avg_volume_50=row["avg_volume_50"], source_rank=row["source_rank"],
            )
            for row in eligible[:MAX_LEADERS]
        ]
        revision = content_revision(json.dumps([r["symbol"] for r in computed], separators=(",", ":")))
        records = [
            {k: row.get(k) for k in ("source_rank", "symbol", "sector", "raw_strength",
                                     "published_percentile", "source_price", "avg_volume_50")}
            for row in computed
        ]
        self._set_records(records)
        self._source_name, self._source_kind = "Computed (Local History)", "computed"
        self._source_revision = revision
        self._source_published_at = self._source_fetched_at = self._source_checked_at = now
        self._source_issue = None
        return RSLeadersResponse(
            status="available", source_name=self._source_name, source_kind=self._source_kind,
            source_revision=revision, source_published_at=now, fetched_at=now, checked_at=now,
            evidence_session=None, freshness="unknown", eligible_count=len(eligible),
            items=selected, issues=[f"Computed locally vs SPY across {len(computed)} cached US stocks."],
        )

    async def compute_local(self) -> RSLeadersResponse:
        """Compute weighted RS vs SPY from cached daily bars in local SQLite."""
        self._load_cache()
        if self._db is None or not hasattr(self._db, "list_cached_us_stocks_with_bars"):
            raise ValueError("Local history storage is unavailable for computed RS.")
        cached = await self._db.list_cached_us_stocks_with_bars(min_bars=64)
        spy = next((row for row in cached if row["symbol"] == "SPY"), None)
        if spy is None:
            raise ValueError("SPY needs at least 64 cached daily bars before computing local RS.")
        equities = [row for row in cached if row["symbol"] != "SPY" and row.get("sector_mapping_status") != "etf"]
        computed = compute_universe_rs(equities, spy["bars"])
        if not computed:
            raise ValueError("No cached US equities have at least 64 daily bars for local RS.")
        self._snapshot = self._build_local_snapshot(computed, self._now().astimezone(dt.UTC))
        self._persist_cache()
        return self._snapshot

    async def _configured_source_url(self) -> str | None:
        if self._db is None or not hasattr(self._db, "get_setting"):
            return None
        raw = await self._db.get_setting("orbit.rs_source_url")
        return validate_custom_rs_url(raw)

    async def _refresh_source(self) -> RSLeadersSourceResponse:
        checked_at = self._now().astimezone(dt.UTC)
        try:
            custom_url = await self._configured_source_url()
            if custom_url:
                metadata, csv_text = await self._fetch_custom_csv(custom_url)
                source_name, source_kind = "Custom URL", "custom_url"
            else:
                metadata, csv_text = await self._fetch_pinned_csv()
                source_name, source_kind = SOURCE, "published"
            revision, published_at = metadata
            records = _parse_csv(csv_text) if csv_text is not None else self._records
            if not records:
                raise ValueError("Fred source CSV is unavailable for its published revision")
            self._set_records(records)
            self._source_name = source_name
            self._source_kind = source_kind
            self._source_revision = revision
            self._source_published_at = published_at
            self._source_checked_at = checked_at
            if csv_text is not None:
                self._source_fetched_at = self._now().astimezone(dt.UTC)
            self._source_issue = None
            if self._snapshot is not None:
                cleaned_issues = [issue for issue in self._snapshot.issues if not issue.startswith("Fred source check failed")]
                status = "stale" if self._freshness(published_at, self._now().astimezone(dt.UTC)) == "stale" else "available"
                self._snapshot = self._snapshot.model_copy(update={
                    "issues": cleaned_issues,
                    "status": status,
                    "source_name": source_name,
                    "source_kind": source_kind,
                })
            self._persist_cache()
            issues = []
        except (httpx.HTTPError, ValueError, csv.Error, OSError, KeyError, TypeError) as exc:
            self._source_checked_at = checked_at
            self._source_issue = f"Fred source check failed; retaining the last validated revision: {exc}"
            log.warning("Fred source metadata/download/validation failed: %s", exc)
            issues = [self._source_issue]
            self._persist_cache()
            if not self._records:
                return RSLeadersSourceResponse(
                    phase="unavailable", source_name=self._source_name, source_kind=self._source_kind,
                    checked_at=checked_at, issues=issues,
                )
        return RSLeadersSourceResponse(
            phase="verifying", source_name=self._source_name, source_kind=self._source_kind,
            source_revision=self._source_revision,
            source_published_at=self._source_published_at,
            fetched_at=self._source_fetched_at,
            checked_at=checked_at,
            freshness=self._freshness(self._source_published_at, self._now().astimezone(dt.UTC)) if self._source_published_at else "unknown",
            eligible_count=sum(_qualifies(row) for row in self._records),
            issues=issues,
        )

    async def _resolve_leaders(self) -> RSLeadersResponse:
        if not self._records:
            if self._snapshot is not None:
                return self._snapshot
            return RSLeadersResponse(
                status="unavailable", freshness="unknown",
                issues=[self._source_issue or "No validated Fred RS source data is available."],
            )

        revision = self._source_revision
        published_at = self._source_published_at
        records = self._records
        eligible = sorted(
            (row for row in records if _qualifies(row)),
            key=lambda row: (-row["raw_strength"], row["source_rank"], row["symbol"]),
        )
        selected: list[RSItem] = []
        issues: list[str] = [self._source_issue] if self._source_issue else []
        unresolved: list[str] = []
        cached_items = {
            item.symbol: item for item in (self._snapshot.items if self._snapshot else [])
            if item.conid is not None
        }
        retry_symbols = set()
        for issue in self._snapshot.issues if self._snapshot else []:
            if issue.startswith(RESOLUTION_ISSUE_PREFIX):
                retry_symbols.update(issue[len(RESOLUTION_ISSUE_PREFIX):].rstrip(".").split(", "))
        attempts = 0
        search_errors = 0
        search_no_matches = 0
        search_ambiguous = 0
        contract_errors = 0
        contract_unconfirmed = 0
        contract_rejected = 0
        for record in eligible:
            if len(selected) >= MAX_LEADERS:
                break
            cached = cached_items.get(record["symbol"])
            if cached is not None:
                selected.append(RSItem(conid=cached.conid, company_name=cached.company_name, **record))
                continue
            if attempts >= MAX_RESOLUTION_ATTEMPTS:
                issues.append(f"Stopped after {MAX_RESOLUTION_ATTEMPTS} stock identity checks to keep IBKR resolution bounded.")
                break
            attempts += 1
            try:
                if record["symbol"] in retry_symbols:
                    matches = await self.ibkr.search_fresh(record["symbol"], sec_type="STK")
                else:
                    matches = await self.ibkr.search(record["symbol"], sec_type="STK")
            except IBKRAuthError:
                raise
            except IBKRError as exc:
                search_errors += 1
                log.warning("IBKR identity lookup failed for Fred ticker %s: %s", record["symbol"], exc)
                unresolved.append(record["symbol"])
                continue

            exact: dict[int, dict[str, Any]] = {}
            for match in matches if isinstance(matches, list) else []:
                if not isinstance(match, dict):
                    continue
                if str(match.get("symbol") or "").strip().upper() != record["symbol"]:
                    continue
                if "STK" not in _security_types(match):
                    continue
                try:
                    conid = int(match.get("conid"))
                except (TypeError, ValueError):
                    continue
                if conid > 0:
                    exact[conid] = match
            if not exact:
                search_no_matches += 1
                unresolved.append(record["symbol"])
                continue
            contract_error = False
            try:
                if record["symbol"] in retry_symbols:
                    definitions = await self.ibkr.security_definitions_fresh(tuple(sorted(exact)))
                else:
                    definitions = await self.ibkr.security_definitions(tuple(sorted(exact)))
                definitions_by_conid = _definitions_by_conid(definitions)
                verification = {
                    conid: _is_verified_us_stock(definitions_by_conid.get(conid), conid, record["symbol"])
                    for conid in exact
                }
                if record["symbol"] not in retry_symbols and None in verification.values():
                    definitions = await self.ibkr.security_definitions_fresh(tuple(sorted(exact)))
                    definitions_by_conid = _definitions_by_conid(definitions)
                    verification = {
                        conid: _is_verified_us_stock(definitions_by_conid.get(conid), conid, record["symbol"])
                        for conid in exact
                    }
            except IBKRAuthError:
                raise
            except IBKRError as exc:
                contract_error = True
                contract_errors += 1
                log.warning("IBKR contract verification failed for Fred ticker %s: %s", record["symbol"], exc)
                verification = {}
            verified_conids = [candidate for candidate, result in verification.items() if result is True]
            if len(verified_conids) != 1 or any(result is None for result in verification.values()):
                if len(verified_conids) > 1:
                    search_ambiguous += 1
                elif not contract_error and any(result is None for result in verification.values()):
                    contract_unconfirmed += 1
                elif not contract_error and verification:
                    contract_rejected += 1
                unresolved.append(record["symbol"])
                continue
            conid = verified_conids[0]
            match = exact[conid]
            company_name = str(match.get("companyName") or match.get("companyHeader") or "").strip() or None
            await self.identity.cache_resolved_identity(
                conid=conid,
                symbol=record["symbol"],
                company_name=company_name or "",
                sec_type="STK",
            )
            selected.append(RSItem(conid=conid, company_name=company_name, **record))

        if unresolved:
            expected = min(MAX_LEADERS, len(eligible))
            log.warning(
                "Fred leader listing resolution incomplete: %d of %d eligible leaders verified after %d IBKR candidates "
                "(search errors %d, no exact matches %d, ambiguous matches %d, contract request errors %d, "
                "unconfirmed contract identities %d, rejected contracts %d)",
                len(selected), expected, attempts, search_errors, search_no_matches, search_ambiguous,
                contract_errors, contract_unconfirmed, contract_rejected,
            )
            issues.append(f"{RESOLUTION_ISSUE_PREFIX}{', '.join(unresolved)}.")
        eligible_count = len(eligible)
        expected = min(MAX_LEADERS, eligible_count)
        if len(selected) < expected:
            issues.append(f"{len(selected)} of {expected} eligible leaders currently have verified US listings.")
        if self._snapshot and unresolved and len(selected) < min(expected, len(self._snapshot.items)):
            issues.append("Keeping the last validated leaders while the new list is verified.")
            self._snapshot = self._snapshot.model_copy(update={
                "issues": list(dict.fromkeys([*self._snapshot.issues, *issues])),
            })
            self._persist_cache()
            return self.get_snapshot()
        fetched_at = self._source_fetched_at or (self._now().astimezone(dt.UTC) if published_at else None)
        freshness = self._freshness(published_at, self._now().astimezone(dt.UTC)) if published_at else "unknown"
        self._snapshot = RSLeadersResponse(
            status="stale" if freshness == "stale" or self._source_issue else "available",
            source_name=self._source_name,
            source_kind=self._source_kind,
            source_revision=revision,
            source_published_at=published_at,
            fetched_at=fetched_at,
            checked_at=self._source_checked_at,
            evidence_session=None,
            freshness=freshness,
            eligible_count=eligible_count,
            items=selected,
            issues=issues,
        )
        self._persist_cache()
        return self._snapshot

    async def _fetch_custom_csv(self, url: str) -> tuple[tuple[str, dt.datetime], str | None]:
        headers = {"User-Agent": "Orbit-Parallax"}
        async with httpx.AsyncClient(timeout=SOURCE_TIMEOUT_SECONDS, headers=headers) as client:
            response = await client.get(url)
            response.raise_for_status()
            text = response.text
            revision = content_revision(text)
            raw_mod = getattr(response, "headers", {}).get("last-modified")
            published_at = self._now().astimezone(dt.UTC)
            if isinstance(raw_mod, str) and raw_mod.strip():
                try:
                    parsed = parsedate_to_datetime(raw_mod)
                    published_at = parsed.astimezone(dt.UTC) if parsed.tzinfo else parsed.replace(tzinfo=dt.UTC)
                except (TypeError, ValueError):
                    pass
            if self._source_revision == revision:
                return (revision, published_at), None
            return (revision, published_at), text

    async def _fetch_pinned_csv(self) -> tuple[tuple[str, dt.datetime], str | None]:
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "Orbit-Parallax"}
        async with httpx.AsyncClient(timeout=SOURCE_TIMEOUT_SECONDS, headers=headers) as client:
            metadata_response = await client.get(
                COMMIT_URL,
                params={"path": OUTPUT_PATH, "per_page": "1", "sha": "main"},
            )
            metadata_response.raise_for_status()
            metadata = metadata_response.json()
            if not isinstance(metadata, list) or not metadata or not isinstance(metadata[0], dict):
                raise ValueError("Fred source has no published stock CSV revision")
            commit = metadata[0]
            revision = commit.get("sha")
            commit_data = commit.get("commit")
            committer = commit_data.get("committer") if isinstance(commit_data, dict) else None
            if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", revision):
                raise ValueError("Fred source revision is invalid")
            if not isinstance(committer, dict):
                raise ValueError("Fred source commit metadata is invalid")
            published_at = _parse_time(committer.get("date"))
            if self._source_revision == revision:
                return (revision, published_at), None
            csv_response = await client.get(RAW_URL.format(revision=revision))
            csv_response.raise_for_status()
            return (revision, published_at), csv_response.text

    def _with_current_freshness(self, snapshot: RSLeadersResponse) -> RSLeadersResponse:
        if snapshot.source_published_at is None:
            return snapshot.model_copy(update={"checked_at": self._source_checked_at or snapshot.checked_at})
        freshness = self._freshness(snapshot.source_published_at, self._now().astimezone(dt.UTC))
        issues = list(snapshot.issues)
        source_issue = self._source_issue or next((issue for issue in issues if issue.startswith("Fred source check failed")), None)
        if source_issue and source_issue not in issues:
            issues.append(source_issue)
        source_failed = source_issue is not None
        return snapshot.model_copy(update={
            "freshness": freshness,
            "status": "stale" if freshness == "stale" or source_failed else snapshot.status if snapshot.status in {"unavailable", "verifying"} else "available",
            "issues": issues,
            "checked_at": self._source_checked_at or snapshot.checked_at,
        })

    @staticmethod
    def _freshness(published_at: dt.datetime, now: dt.datetime) -> str:
        return "stale" if now - published_at > STALE_AFTER else "unknown"

    def _load_cache(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        loaded = load_rs_cache(self.cache_path, default_source_name=SOURCE)
        if loaded is None:
            return
        self._snapshot = self._with_current_freshness(loaded.snapshot) if loaded.snapshot else None
        self._set_records(loaded.records)
        self._source_name = loaded.source_name
        self._source_kind = loaded.source_kind
        self._source_revision = loaded.source_revision
        self._source_published_at = loaded.source_published_at
        self._source_fetched_at = loaded.source_fetched_at
        self._source_checked_at = loaded.source_checked_at
        self._source_issue = loaded.source_issue

    def _persist_cache(self) -> None:
        persist_rs_cache(self.cache_path, CachedRSState(
            snapshot=self._snapshot,
            records=self._records,
            source_name=self._source_name,
            source_kind=self._source_kind,
            source_revision=self._source_revision,
            source_published_at=self._source_published_at,
            source_fetched_at=self._source_fetched_at,
            source_checked_at=self._source_checked_at,
            source_issue=self._source_issue,
        ))

    def _finish_refresh(self, key: str, flight: _RefreshFlight, task: asyncio.Task[Any]) -> None:
        if self._flights.get(key) is flight:
            self._flights.pop(key, None)
        try:
            task.exception()
        except asyncio.CancelledError:
            pass
