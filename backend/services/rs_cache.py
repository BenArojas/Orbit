"""Atomic JSON cache persistence and validation for RS Leaders snapshots."""
from __future__ import annotations

import datetime as dt
import json
import logging
import math
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from domain.rs_source import parse_utc_timestamp
from models.rs import RSLeadersResponse, RSSourceKind

log = logging.getLogger("parallax.services.rs_leaders")

SCHEMA_VERSION = 2
_VALID_KINDS: frozenset[str] = frozenset({"published", "custom_url", "manual_csv", "computed"})


@dataclass
class CachedRSState:
    snapshot: RSLeadersResponse | None
    records: list[dict[str, Any]]
    source_name: str
    source_kind: RSSourceKind
    source_revision: str | None
    source_published_at: dt.datetime | None
    source_fetched_at: dt.datetime | None
    source_checked_at: dt.datetime | None
    source_issue: str | None


def _cached_time(value: Any) -> dt.datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return parse_utc_timestamp(value)
    except ValueError:
        return None


def validate_cached_record(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("saved RS row is invalid")
    source_rank = value.get("source_rank")
    symbol = value.get("symbol")
    sector = value.get("sector")
    if isinstance(source_rank, bool) or not isinstance(source_rank, int) or source_rank <= 0:
        raise ValueError("saved RS rank is invalid")
    if not isinstance(symbol, str) or not symbol.strip():
        raise ValueError("saved RS symbol is invalid")
    if sector is not None and not isinstance(sector, str):
        raise ValueError("saved RS sector is invalid")

    record: dict[str, Any] = {"source_rank": source_rank, "symbol": symbol.strip().upper(), "sector": sector}
    for field in ("raw_strength", "source_price", "avg_volume_50"):
        number = value.get(field)
        if number is not None and (
            isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(number)
        ):
            raise ValueError(f"saved RS {field} is invalid")
        record[field] = number

    percentile = value.get("published_percentile")
    if percentile is not None and (isinstance(percentile, bool) or not isinstance(percentile, int) or not 0 <= percentile <= 99):
        raise ValueError("saved RS percentile is invalid")
    record["published_percentile"] = percentile
    return record


def load_rs_cache(cache_path: Path, *, default_source_name: str) -> CachedRSState | None:
    try:
        envelope = json.loads(cache_path.read_text(encoding="utf-8"))
        if not isinstance(envelope, dict) or envelope.get("schema_version") != SCHEMA_VERSION:
            return None
        snapshot_data = envelope.get("snapshot")
        records = envelope.get("records")
        if snapshot_data is not None and not isinstance(snapshot_data, dict) or not isinstance(records, list):
            return None
        validated = [validate_cached_record(row) for row in records]
        snapshot = RSLeadersResponse.model_validate(snapshot_data) if isinstance(snapshot_data, dict) else None
        raw_name = envelope.get("source_name")
        source_name = raw_name.strip() if isinstance(raw_name, str) and raw_name.strip() else (
            snapshot.source_name if snapshot else default_source_name
        )
        raw_kind = envelope.get("source_kind")
        source_kind: RSSourceKind = raw_kind if raw_kind in _VALID_KINDS else (
            snapshot.source_kind if snapshot else "published"
        )
        raw_rev = envelope.get("source_revision")
        fallback_rev = snapshot.source_revision if snapshot else None
        revision = raw_rev if isinstance(raw_rev, str) and re.fullmatch(r"[0-9a-fA-F]{40}", raw_rev) else fallback_rev
        issue = envelope.get("source_issue")
        return CachedRSState(
            snapshot=snapshot,
            records=validated,
            source_name=source_name,
            source_kind=source_kind,
            source_revision=revision,
            source_published_at=_cached_time(envelope.get("source_published_at")) or (snapshot.source_published_at if snapshot else None),
            source_fetched_at=_cached_time(envelope.get("source_fetched_at")) or (snapshot.fetched_at if snapshot else None),
            source_checked_at=_cached_time(envelope.get("source_checked_at")) or (snapshot.checked_at if snapshot else None),
            source_issue=issue if isinstance(issue, str) and issue else None,
        )
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError, KeyError) as exc:
        log.warning("Ignoring invalid saved Fred RS snapshot: %s", exc)
        return None


def persist_rs_cache(cache_path: Path, state: CachedRSState) -> None:
    if state.snapshot is None and not state.records and state.source_checked_at is None:
        return
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        envelope = {
            "schema_version": SCHEMA_VERSION,
            "snapshot": state.snapshot.model_dump(mode="json") if state.snapshot else None,
            "source_name": state.source_name,
            "source_kind": state.source_kind,
            "source_revision": state.source_revision,
            "source_published_at": state.source_published_at.isoformat() if state.source_published_at else None,
            "source_fetched_at": state.source_fetched_at.isoformat() if state.source_fetched_at else None,
            "source_checked_at": state.source_checked_at.isoformat() if state.source_checked_at else None,
            "source_issue": state.source_issue,
            "records": state.records,
        }
        temp_path = cache_path.with_suffix(cache_path.suffix + ".tmp")
        with temp_path.open("w", encoding="utf-8") as target:
            json.dump(envelope, target, separators=(",", ":"), allow_nan=False)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temp_path, cache_path)
    except OSError as exc:
        log.warning("Could not persist Fred RS snapshot: %s", exc)
