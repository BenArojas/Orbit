"""Pure XNYS-aligned bar resampling (1d -> 1w / 1m) and split detection."""
from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo

from domain.xnys_calendar import is_period_completed

_ET = ZoneInfo("America/New_York")


def _bar_day(bar: dict) -> date:
    return datetime.fromtimestamp(bar["t"] / 1000, timezone.utc).date()


def _bucket_start(day: date, target: Literal["1 week", "1 month"]) -> date:
    if target == "1 week":
        return day - timedelta(days=day.weekday())
    return day.replace(day=1)


def _period_complete(start: date, target: Literal["1 week", "1 month"], now: datetime) -> bool:
    if target == "1 week":
        end = start + timedelta(days=6)
    else:
        end = date(start.year, start.month, monthrange(start.year, start.month)[1])
    return is_period_completed(start, end, now)


def _aggregate_groups(rows: list[dict], target: Literal["1 week", "1 month"]) -> list[dict]:
    ordered = sorted(rows, key=lambda item: item["t"])
    buckets: dict[date, dict] = {}
    for b in ordered:
        bucket = _bucket_start(_bar_day(b), target)
        h, l, c, v = float(b["h"]), float(b["l"]), float(b["c"]), float(b["v"])
        acc = buckets.get(bucket)
        if acc is None:
            buckets[bucket] = {
                "bucket": bucket,
                "t": int(b["t"]),
                "o": float(b["o"]),
                "h": h,
                "l": l,
                "c": c,
                "v": v,
            }
        else:
            if h > acc["h"]:
                acc["h"] = h
            if l < acc["l"]:
                acc["l"] = l
            acc["c"] = c
            acc["v"] += v
    return list(buckets.values())


def resample_daily_bars(
    daily_bars: list[dict],
    target: Literal["1 week", "1 month"],
    *,
    now: datetime,
) -> list[dict]:
    """Derive completed weekly or monthly bars locally from daily bars."""
    if not daily_bars:
        return []
    grouped = _aggregate_groups(daily_bars, target)
    now_et = now.astimezone(_ET).date()
    current_bucket = _bucket_start(now_et, target)
    result: list[dict] = []
    for row in grouped:
        bucket: date = row["bucket"]
        if bucket > current_bucket:
            continue
        if bucket == current_bucket and not _period_complete(bucket, target, now):
            continue
        result.append({
            "t": row["t"], "o": row["o"], "h": row["h"],
            "l": row["l"], "c": row["c"], "v": row["v"],
        })
    return result


def has_split_adjustment(
    cached_tail: list[dict],
    fresh_bars: list[dict],
    *,
    rel_tol: float = 1e-3,
) -> bool:
    """Return True if overlapping daily closes diverged (indicating a split/adjustment)."""
    if not cached_tail or not fresh_bars:
        return False
    fresh_by_day = {_bar_day(b): float(b["c"]) for b in fresh_bars if b.get("c")}
    for bar in cached_tail:
        day = _bar_day(bar)
        fresh_close = fresh_by_day.get(day)
        cached_close = float(bar.get("c") or 0)
        if fresh_close is None or cached_close <= 0:
            continue
        if abs(fresh_close - cached_close) / cached_close > rel_tol:
            return True
    return False
