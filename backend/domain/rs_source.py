"""Pure RS CSV parsing, URL validation, and local weighted RS calculation."""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import ipaddress
import math
from typing import Any
from urllib.parse import urlparse

REQUIRED_COLUMNS = {
    "Rank", "Ticker", "Sector", "Relative Strength", "Percentile", "Price", "AvgVol50",
}
MAX_IMPORT_BYTES = 5 * 1024 * 1024
_RS_WINDOWS: tuple[tuple[int, float], ...] = (
    (63, 0.4),
    (126, 0.2),
    (189, 0.2),
    (252, 0.2),
)


def parse_utc_timestamp(value: Any) -> dt.datetime:
    if not isinstance(value, str):
        raise ValueError("RS source has no publication timestamp")
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("RS source timestamp is missing its timezone")
    return parsed.astimezone(dt.UTC)


def parse_csv_number(row: dict[str, str | None], column: str) -> float | None:
    raw = (row.get(column) or "").strip()
    if not raw:
        return None
    try:
        result = float(raw)
    except ValueError as exc:
        raise ValueError(f"RS CSV has an invalid {column} value") from exc
    if not math.isfinite(result):
        raise ValueError(f"RS CSV has a non-finite {column} value")
    return result


def parse_rs_csv(payload: str) -> list[dict[str, Any]]:
    if len(payload.encode("utf-8")) > MAX_IMPORT_BYTES:
        raise ValueError("RS CSV exceeds 5 MB size limit")
    reader = csv.DictReader(io.StringIO(payload))
    if not reader.fieldnames or REQUIRED_COLUMNS - set(reader.fieldnames):
        missing = sorted(REQUIRED_COLUMNS - set(reader.fieldnames or []))
        raise ValueError(f"RS CSV is missing required columns: {', '.join(missing)}")

    records: list[dict[str, Any]] = []
    symbols: set[str] = set()
    for line, row in enumerate(reader, start=2):
        records.append(_parse_csv_row(row, line, symbols))
    if not records:
        raise ValueError("RS CSV contains no stock rows")
    return records


def _parse_csv_row(row: dict[str, str | None], line: int, symbols: set[str]) -> dict[str, Any]:
    if None in row:
        raise ValueError(f"RS CSV row {line} has extra fields")
    ticker = (row.get("Ticker") or "").strip().upper()
    try:
        source_rank = int((row.get("Rank") or "").strip())
    except ValueError as exc:
        raise ValueError(f"RS CSV row {line} has an invalid Rank") from exc
    if not ticker or source_rank <= 0:
        raise ValueError(f"RS CSV row {line} has no valid ticker or rank")
    if ticker in symbols:
        raise ValueError(f"RS CSV has duplicate ticker {ticker}")
    symbols.add(ticker)

    percentile = _parse_percentile(row, line)
    return {
        "source_rank": source_rank,
        "symbol": ticker,
        "sector": (row.get("Sector") or "").strip() or None,
        "raw_strength": parse_csv_number(row, "Relative Strength"),
        "published_percentile": percentile,
        "source_price": parse_csv_number(row, "Price"),
        "avg_volume_50": parse_csv_number(row, "AvgVol50"),
    }


def _parse_percentile(row: dict[str, str | None], line: int) -> int | None:
    value = parse_csv_number(row, "Percentile")
    if value is None:
        return None
    if not value.is_integer() or not 0 <= value <= 99:
        raise ValueError(f"RS CSV row {line} has an invalid Percentile")
    return int(value)


def qualifies_leader_row(row: dict[str, Any]) -> bool:
    return (
        row["source_price"] is not None
        and row["source_price"] >= 10
        and row["avg_volume_50"] is not None
        and row["avg_volume_50"] >= 500_000
        and row["raw_strength"] is not None
    )


def content_revision(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:40]


def validate_custom_rs_url(raw: str | None) -> str | None:
    """Validate an optional user-configured HTTPS CSV URL (rejecting local/private hosts)."""
    text = (raw or "").strip()
    if not text:
        return None
    parsed = urlparse(text)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Custom RS source URL must use https:// with a valid hostname")
    host = parsed.hostname.lower().rstrip(".")
    if host in {"localhost", "ip6-localhost"} or host.endswith(".local"):
        raise ValueError("Custom RS source URL cannot target local hosts")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return text
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
        raise ValueError("Custom RS source URL cannot target private or loopback IP addresses")
    return text


def _weighted_return(closes: list[float]) -> float | None:
    if len(closes) < 64 or closes[-1] <= 0:
        return None
    total_weight = 0.0
    weighted = 0.0
    latest = closes[-1]
    for lookback, weight in _RS_WINDOWS:
        if len(closes) > lookback and closes[-(lookback + 1)] > 0:
            weighted += weight * (latest / closes[-(lookback + 1)])
            total_weight += weight
    return weighted / total_weight if total_weight > 0 else None


def compute_universe_rs(
    stocks: list[dict[str, Any]],
    spy_bars: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Compute IBD-style weighted relative strength (vs SPY) from completed daily bars."""
    spy_closes = [float(b["c"]) for b in spy_bars if b.get("c") is not None]
    spy_score = _weighted_return(spy_closes)
    if spy_score is None or spy_score <= 0:
        return []

    scored: list[dict[str, Any]] = []
    for entry in stocks:
        item = _score_local_stock(entry, spy_score)
        if item is not None:
            scored.append(item)
    if not scored:
        return []

    scored.sort(key=lambda row: (-row["raw_strength"], row["symbol"]))
    total = len(scored)
    for idx, row in enumerate(scored, start=1):
        row["source_rank"] = idx
        row["published_percentile"] = 99 if total == 1 else int(round(((total - idx) / (total - 1)) * 99))
    return scored


def _score_local_stock(entry: dict[str, Any], spy_score: float) -> dict[str, Any] | None:
    bars = entry.get("bars") or []
    closes = [float(b["c"]) for b in bars if b.get("c") is not None]
    stock_score = _weighted_return(closes)
    if stock_score is None:
        return None
    recent_vols = [float(b["v"]) for b in bars[-50:] if b.get("v") is not None]
    avg_vol_50 = round(sum(recent_vols) / len(recent_vols), 2) if recent_vols else None
    return {
        "conid": entry.get("conid"),
        "symbol": str(entry["symbol"]).strip().upper(),
        "company_name": entry.get("company_name"),
        "sector": entry.get("sector"),
        "raw_strength": round((stock_score / spy_score) * 100.0, 2),
        "source_price": round(closes[-1], 4),
        "avg_volume_50": avg_vol_50,
    }
