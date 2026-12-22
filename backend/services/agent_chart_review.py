from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from math import isfinite

from models.agent_review import ReviewFinding, ReviewSnapshot, SetupSelection
from services.comparison_registry import extract_scope_guard
from services.plan_values import ET


def register_chart(adapter, guard, chart, extended):
    if guard is None or extract_scope_guard(adapter) != guard or not chart["completed_bars_only"]:
        return
    cache = getattr(adapter, "_agent_chart_reviews", None)
    if cache is None:
        cache = adapter._agent_chart_reviews = OrderedDict()
    key = (chart["conid"], chart["timeframe"], extended)
    if not chart["candles"]:
        cache.pop(key, None)
        return
    last = chart["candles"][-1]
    opened, closed = last["open"], last["close"]
    if not all(isfinite(n) and n > 0 for n in (opened, closed, last["time"])):
        return
    stamp = datetime.fromtimestamp(last["time"], timezone.utc)
    now = datetime.now(timezone.utc)
    if stamp > now or (key in cache and cache[key][0] == guard and stamp < cache[key][2]):
        return
    cache.pop(key, None)
    ref = sha256(repr((guard, key, stamp, opened, closed)).encode()).hexdigest()
    chart["chart_ref"] = ref
    cache[key] = (guard, ref, stamp, opened, closed, now + timedelta(minutes=6))
    if len(cache) > 64:
        cache.popitem(last=False)


def chart_review(selection: SetupSelection, adapter) -> ReviewSnapshot | None:
    if selection.kind != "chart" or not selection.chart_ref:
        return None
    key = (selection.conid, selection.timeframe, selection.include_extended)
    entry = getattr(adapter, "_agent_chart_reviews", {}).get(key)
    if not entry:
        return None
    guard, ref, stamp, opened, closed, deadline = entry
    if ref != selection.chart_ref or guard != extract_scope_guard(adapter):
        return None
    if guard.connection_id != selection.connection_id or deadline <= datetime.now(timezone.utc):
        return None
    direction = "above" if closed > opened else "below" if closed < opened else "at"
    when = stamp.strftime("%Y-%m-%d") if selection.timeframe in {"1d", "1w", "1m"} else (
        stamp.astimezone(ET).strftime("%Y-%m-%d %H:%M ET")
    )
    finding = ReviewFinding(
        code="setup_chart_observation", title=f"Historical bar closed {direction} its open",
        detail=f"The completed {selection.timeframe} bar dated {when} opened at {opened:g} and closed at {closed:g}.",
        facts=[f"chart_close_{direction}_open"],
        recheck="Compare the next completed bar. The forming candle is excluded.",
    )
    return ReviewSnapshot(
        status="ready", label="Chart review", findings=[finding], observed_at=stamp,
        valid_until=deadline, fingerprint=f"chart:v1:{ref}",
    )
