"""Pure builder for 1-click Trade Replay chart data, markers, and planned levels."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from domain.trade_story import utc
from services.plan_values import ET


def _et_date(iso_value: str | None) -> str | None:
    if not iso_value:
        return None
    try:
        dt = datetime.fromisoformat(iso_value)
        return dt.astimezone(ET).date().isoformat() if dt.tzinfo else None
    except (TypeError, ValueError):
        return None


def _bar_time_for_iso(iso_value: str | None, bar_by_date: dict[str, int]) -> int | None:
    day = _et_date(iso_value)
    if day and day in bar_by_date:
        return bar_by_date[day]
    if not iso_value:
        return None
    try:
        dt = datetime.fromisoformat(iso_value)
        return int(dt.timestamp()) if dt.tzinfo else None
    except (TypeError, ValueError):
        return None


def _window_candles(daily_bars: list[dict], opened_at: str | None, closed_at: str | None) -> list[dict]:
    if not daily_bars:
        return []
    start_str, end_str = _et_date(opened_at), _et_date(closed_at) or _et_date(opened_at)
    if start_str and end_str:
        s_date = (datetime.fromisoformat(start_str) - timedelta(days=10)).date().isoformat()
        e_date = (datetime.fromisoformat(end_str) + timedelta(days=5)).date().isoformat()
        selected = [b for b in daily_bars if s_date <= b["date"] <= e_date]
    else:
        selected = daily_bars[-30:]
    return [
        {
            "time": int(b["t"] // 1000),
            "open": float(b["o"]),
            "high": float(b["h"]),
            "low": float(b["l"]),
            "close": float(b["c"]),
            "volume": float(b["v"]),
            "_date": b["date"],
        }
        for b in selected
    ]


def _is_entry_fill(fill: dict, direction: str, short_spread_conid: int | None) -> bool:
    if short_spread_conid is not None and fill.get("conid") == short_spread_conid and fill.get("side") == "SLD":
        return True
    return fill.get("side") == ("SLD" if direction == "short" else "BOT")


def _fill_markers(ordered_fills: list[dict], refs: dict, direction: str, bar_by_date: dict[str, int], short_spread_conid: int | None = None) -> list[dict]:
    exit_fills = [f for f in ordered_fills if not _is_entry_fill(f, direction, short_spread_conid)]
    last_exit_id = exit_fills[-1]["execution_id"] if exit_fills else None
    markers: list[dict] = []
    for fill in ordered_fills:
        at = utc(fill.get("executed_at"))
        ref = refs.get(fill.get("order_ref"))
        role = str(json.loads(ref["payload"]).get("role", "")).lower() if ref else ""
        if _is_entry_fill(fill, direction, short_spread_conid):
            kind, label = "entry", f"Entry ({fill['quantity']} @ {fill['price']})"
        elif "trim" in role:
            kind, label = "partial_trim", f"Partial trim ({fill['quantity']} @ {fill['price']})"
        elif "target" in role:
            kind, label = "target", f"Target fill ({fill['quantity']} @ {fill['price']})"
        elif fill["execution_id"] == last_exit_id:
            kind, label = "exit", f"Final exit ({fill['quantity']} @ {fill['price']})"
        else:
            kind, label = "partial_trim", f"Partial exit ({fill['quantity']} @ {fill['price']})"
        markers.append({
            "id": f"fill:{fill['execution_id']}",
            "time": _bar_time_for_iso(fill.get("executed_at"), bar_by_date),
            "at": at,
            "price": float(fill["price"]),
            "kind": kind,
            "label": label,
            "detail": f"{fill.get('side', '')} {fill['quantity']} at ${fill['price']}",
        })
    return markers


def _stop_move_markers(events: list[dict], bar_by_date: dict[str, int]) -> tuple[list[dict], float | None]:
    markers: list[dict] = []
    final_stop: float | None = None
    labels = {
        "stop_tightened": "Stop tightened",
        "stop_to_entry": "Stop to entry",
        "stop_widened": "Stop widened",
        "stop_trailing_enabled": "Trailing stop enabled",
    }
    for idx, event in enumerate(events):
        kind = event["kind"]
        if kind not in labels:
            continue
        payload = event["payload"]
        raw_new = payload.get("new_stop")
        price = float(raw_new) if raw_new is not None else None
        if price is not None:
            final_stop = price
        at_raw = payload.get("at") or payload.get("created_at")
        detail = f"${payload.get('old_stop')} -> ${raw_new}" if raw_new is not None else payload.get("order_type")
        markers.append({
            "id": f"stop:{idx}",
            "time": _bar_time_for_iso(at_raw, bar_by_date),
            "at": utc(at_raw),
            "price": price,
            "kind": "stop_move",
            "label": labels[kind],
            "detail": detail,
        })
    return markers, final_stop


def _planned_levels(draft, final_stop: float | None) -> list[dict]:
    levels = [{"kind": "entry", "label": f"Planned entry (${draft.entry})", "price": float(draft.entry)}]
    if draft.stop is not None:
        levels.append({"kind": "initial_stop", "label": f"Initial stop (${draft.stop})", "price": float(draft.stop)})
    if final_stop is not None and (draft.stop is None or abs(final_stop - float(draft.stop)) > 1e-6):
        levels.append({"kind": "final_stop", "label": f"Final stop (${final_stop:.2f})", "price": final_stop})
    for idx, target in enumerate(draft.targets, start=1):
        levels.append({"kind": "target", "label": f"Target {idx} (${target})", "price": float(target)})
    return levels


def build_trade_replay(
    plan_id: str,
    draft,
    symbol: str | None,
    ordered_fills: list[dict],
    refs: dict,
    events: list[dict],
    daily_bars: list[dict],
    opened_at: str | None,
    closed_at: str | None,
) -> dict:
    raw_candles = _window_candles(daily_bars, opened_at, closed_at)
    bar_by_date = {c["_date"]: c["time"] for c in raw_candles}
    candles = [{k: v for k, v in c.items() if k != "_date"} for c in raw_candles]
    stop_markers, final_stop = _stop_move_markers(events, bar_by_date)
    short_cid = draft.spread.short_conid if draft.instrument == "option_spread" and draft.spread else None
    markers = _fill_markers(ordered_fills, refs, draft.direction, bar_by_date, short_cid) + stop_markers
    markers.sort(key=lambda m: (m["at"] is None, m["at"] or "", m["id"]))
    return {
        "plan_id": plan_id,
        "conid": draft.conid,
        "symbol": symbol,
        "instrument": draft.instrument,
        "direction": draft.direction,
        "timeframe": "1d",
        "bars_available": len(candles) > 0,
        "candles": candles,
        "markers": markers,
        "levels": _planned_levels(draft, final_stop),
    }
