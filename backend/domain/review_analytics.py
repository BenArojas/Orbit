"""Pure local Review analytics: slippage, MAE/MFE, discipline, equity curve, and slices."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from services.plan_values import ET

_DISCIPLINE_LABELS = {
    "followed_plan": "Followed plan",
    "widened_stop": "Widened stop",
    "early_exit": "Early exit",
    "deviated": "Any deviation",
}
_POSTURE_ORDER = ("healthy", "selective", "defensive", "unrecorded")
_POSTURE_LABELS = {
    "healthy": "Healthy market",
    "selective": "Selective market",
    "defensive": "Defensive market",
    "unrecorded": "Unrecorded posture",
}
_TOD_ORDER = ("premarket", "open_drive", "midday", "power_hour", "after_hours", "unknown")
_TOD_LABELS = {
    "premarket": "Premarket (<9:30 ET)",
    "open_drive": "Open drive (9:30-10:30 ET)",
    "midday": "Midday (10:30-14:30 ET)",
    "power_hour": "Power hour (14:30-16:00 ET)",
    "after_hours": "After hours (>=16:00 ET)",
    "unknown": "Time unavailable",
}


def _dec(value: str | float | int | Decimal) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _et_datetime(iso_value: str | None) -> datetime | None:
    if not iso_value:
        return None
    try:
        dt = datetime.fromisoformat(iso_value)
        return dt.astimezone(ET) if dt.tzinfo else None
    except (TypeError, ValueError):
        return None


def time_of_day_bucket(opened_at: str | None) -> str:
    dt = _et_datetime(opened_at)
    if dt is None:
        return "unknown"
    minutes = dt.hour * 60 + dt.minute
    if minutes < 9 * 60 + 30:
        return "premarket"
    if minutes < 10 * 60 + 30:
        return "open_drive"
    if minutes < 14 * 60 + 30:
        return "midday"
    if minutes < 16 * 60:
        return "power_hour"
    return "after_hours"


def _effective_fills(ordered_fills: list[dict]) -> list[dict]:
    bag_refs = {f.get("order_ref") for f in ordered_fills if f.get("sec_type") == "BAG" and f.get("order_ref")}
    return [f for f in ordered_fills if not (f.get("order_ref") in bag_refs and f.get("sec_type") != "BAG")]


def _spread_entry_summary(draft, fills: list[dict]) -> tuple[Decimal | None, Decimal, str | None]:
    bag_fills = [f for f in fills if f.get("sec_type") == "BAG" and f.get("side") == "BOT"]
    if bag_fills:
        qty = sum((_dec(f["quantity"]) for f in bag_fills), Decimal(0))
        notional = sum((_dec(f["quantity"]) * _dec(f["price"]) for f in bag_fills), Decimal(0))
        return (notional / qty if qty > 0 else None), qty, bag_fills[0].get("executed_at")
    spread = draft.spread
    if not spread:
        return None, Decimal(0), None
    long_f = [f for f in fills if f.get("conid") == spread.long_conid and f.get("side") == "BOT"]
    short_f = [f for f in fills if f.get("conid") == spread.short_conid and f.get("side") == "SLD"]
    long_q = sum((_dec(f["quantity"]) for f in long_f), Decimal(0))
    short_q = sum((_dec(f["quantity"]) for f in short_f), Decimal(0))
    if long_q <= 0 or long_q != short_q:
        return None, Decimal(0), None
    net_debit = (
        sum((_dec(f["quantity"]) * _dec(f["price"]) for f in long_f), Decimal(0))
        - sum((_dec(f["quantity"]) * _dec(f["price"]) for f in short_f), Decimal(0))
    )
    return net_debit / long_q, long_q, long_f[0].get("executed_at")


def entry_fill_summary(draft, ordered_fills: list[dict]) -> tuple[Decimal | None, Decimal, str | None]:
    effective = _effective_fills(ordered_fills)
    if draft.instrument == "option_spread":
        return _spread_entry_summary(draft, effective)
    entry_side = "SLD" if draft.direction == "short" else "BOT"
    fills = [f for f in effective if f.get("side") == entry_side]
    if not fills:
        return None, Decimal(0), None
    qty_sum = sum((_dec(f["quantity"]) for f in fills), Decimal(0))
    if qty_sum <= 0:
        return None, Decimal(0), None
    notional = sum((_dec(f["quantity"]) * _dec(f["price"]) for f in fills), Decimal(0))
    return notional / qty_sum, qty_sum, fills[0].get("executed_at")


def compute_execution_quality(
    draft,
    ordered_fills: list[dict],
    planned_risk_usd: Decimal | None,
) -> tuple[dict, Decimal | None, Decimal, str | None]:
    avg_entry, qty_sum, opened_at = entry_fill_summary(draft, ordered_fills)
    if avg_entry is None:
        return {"planned_entry": str(draft.entry), "avg_entry": None, "slippage_cents": None, "slippage_r": None}, None, Decimal(0), None
    adverse = (draft.entry - avg_entry) if draft.direction == "short" else (avg_entry - draft.entry)
    multiplier = Decimal(100) if draft.instrument in ("option", "option_spread") else Decimal(1)
    slip_usd = adverse * qty_sum * multiplier
    slip_cents = f"{(adverse * Decimal(100)):.2f}"
    slip_r = f"{(slip_usd / planned_risk_usd):.4f}" if planned_risk_usd and planned_risk_usd > 0 else None
    quality = {
        "planned_entry": f"{draft.entry:.4f}",
        "avg_entry": f"{avg_entry:.4f}",
        "slippage_cents": slip_cents,
        "slippage_r": slip_r,
    }
    return quality, avg_entry, qty_sum, opened_at


def _daily_exposure(ordered_fills: list[dict], direction: str, bar_dates: list[str]) -> dict[str, tuple[Decimal, Decimal]]:
    entry_side = "SLD" if direction == "short" else "BOT"
    by_day: dict[str, list[tuple[bool, Decimal, Decimal]]] = defaultdict(list)
    for fill in _effective_fills(ordered_fills):
        dt = _et_datetime(fill.get("executed_at"))
        if dt is not None:
            by_day[dt.date().isoformat()].append((fill.get("side") == entry_side, _dec(fill["quantity"]), _dec(fill["price"])))
    qty, cost, result = Decimal(0), Decimal(0), {}
    for day in sorted(set(bar_dates) | set(by_day)):
        peak_q, day_avg = qty, (cost / qty if qty > 0 else Decimal(0))
        for is_entry, q, px in by_day.get(day, ()):
            if is_entry:
                qty, cost = qty + q, cost + q * px
                day_avg = cost / qty if qty > 0 else day_avg
            else:
                new_q = max(Decimal(0), qty - q)
                cost = (cost * new_q / qty) if qty > 0 else Decimal(0)
                qty = new_q
            peak_q = max(peak_q, qty)
        result[day] = (peak_q, day_avg)
    return result


def compute_excursion(
    draft, avg_entry: Decimal | None, qty_sum: Decimal, opened_at: str | None, closed_at: str | None,
    planned_risk_usd: Decimal | None, daily_bars: list[dict], ordered_fills: list[dict] | None = None,
) -> dict:
    empty = {"mae_usd": None, "mae_r": None, "mfe_usd": None, "mfe_r": None, "source": "unavailable"}
    start_dt, end_dt = _et_datetime(opened_at), _et_datetime(closed_at)
    if draft.instrument == "option_spread" or avg_entry is None or qty_sum <= 0 or not daily_bars or not start_dt or not end_dt:
        return empty
    start_d, end_d = start_dt.date().isoformat(), end_dt.date().isoformat()
    window = [b for b in daily_bars if start_d <= b["date"] <= end_d]
    if not window:
        return empty
    exposure = _daily_exposure(ordered_fills or [], draft.direction, [b["date"] for b in window])
    mult = Decimal(100) if draft.instrument == "option" else Decimal(1)
    mae_usd, mfe_usd = Decimal(0), Decimal(0)
    for bar in window:
        day_qty, day_avg = exposure.get(bar["date"], (qty_sum, avg_entry)) if ordered_fills else (qty_sum, avg_entry)
        if day_qty <= 0 or day_avg <= 0:
            continue
        low, high = _dec(bar["l"]), _dec(bar["h"])
        adv = min(Decimal(0), day_avg - high) if draft.direction == "short" else min(Decimal(0), low - day_avg)
        fav = max(Decimal(0), day_avg - low) if draft.direction == "short" else max(Decimal(0), high - day_avg)
        mae_usd, mfe_usd = min(mae_usd, adv * day_qty * mult), max(mfe_usd, fav * day_qty * mult)
    has_risk = planned_risk_usd is not None and planned_risk_usd > 0
    return {
        "mae_usd": f"{mae_usd:.2f}", "mae_r": f"{(mae_usd / planned_risk_usd):.4f}" if has_risk else None,
        "mfe_usd": f"{mfe_usd:.2f}", "mfe_r": f"{(mfe_usd / planned_risk_usd):.4f}" if has_risk else None,
        "source": "cached_daily_bars",
    }


def _final_exit_was_planned(ordered_fills: list[dict], refs: dict, direction: str) -> bool:
    exit_side = "BOT" if direction == "short" else "SLD"
    exits = [f for f in _effective_fills(ordered_fills) if f.get("side") == exit_side]
    if not exits:
        return False
    ref = refs.get(exits[-1].get("order_ref"))
    if not ref:
        return False
    role = str(json.loads(ref["payload"]).get("role", "")).lower()
    return "target" in role or "stop" in role


def classify_discipline(status: str, events: list[dict], ordered_fills: list[dict], refs: dict, direction: str = "long") -> str:
    if status != "closed":
        return "open"
    widened = any(e["kind"] == "stop_widened" for e in events)
    has_fork = any(e["kind"] == "fork_resolved" and e.get("payload", {}).get("choice") == "exit" for e in events)
    manual_exit = any(e["kind"] == "trade_exited" for e in events)
    early = manual_exit and not has_fork and not _final_exit_was_planned(ordered_fills, refs, direction)
    if widened and early:
        return "widened_and_early"
    if widened:
        return "widened_stop"
    if early:
        return "early_exit"
    return "followed_plan"


def _slice_stat(key: str, label: str, trades: list[dict]) -> dict:
    count = len(trades)
    nets = [_dec(t["net_realized_usd"]) for t in trades]
    wins = sum(1 for n in nets if n > 0)
    r_vals = [_dec(t["realized_r"]) for t in trades if t.get("realized_r") is not None]
    total_r = sum(r_vals, Decimal(0)) if r_vals else None
    return {
        "key": key, "label": label, "trades": count, "wins": wins,
        "win_rate": f"{Decimal(wins) / count:.4f}",
        "average_r": f"{total_r / len(r_vals):.4f}" if total_r is not None else None,
        "total_r": f"{total_r:.4f}" if total_r is not None else None,
        "net_realized_usd": f"{sum(nets, Decimal(0)):.2f}",
    }


def _build_equity_curve(closed: list[dict]) -> tuple[list[dict], Decimal, Decimal | None]:
    curve: list[dict] = []
    cum_usd, peak_usd, min_dd_usd = Decimal(0), Decimal(0), Decimal(0)
    cum_r, peak_r, min_dd_r, any_r = Decimal(0), Decimal(0), Decimal(0), False
    for trade in closed:
        t_usd = _dec(trade["net_realized_usd"])
        cum_usd += t_usd
        peak_usd = max(peak_usd, cum_usd)
        dd_usd = cum_usd - peak_usd
        min_dd_usd = min(min_dd_usd, dd_usd)
        t_r = _dec(trade["realized_r"]) if trade.get("realized_r") is not None else None
        dd_r = None
        if t_r is not None:
            any_r, cum_r = True, cum_r + t_r
            peak_r = max(peak_r, cum_r)
            dd_r = cum_r - peak_r
            min_dd_r = min(min_dd_r, dd_r)
        curve.append({
            "at": trade["closed_at"] or "", "plan_id": trade["plan_id"], "symbol": trade.get("symbol"),
            "trade_usd": f"{t_usd:.2f}", "cumulative_usd": f"{cum_usd:.2f}",
            "trade_r": f"{t_r:.4f}" if t_r is not None else None,
            "cumulative_r": f"{cum_r:.4f}" if any_r else None,
            "drawdown_usd": f"{dd_usd:.2f}", "drawdown_r": f"{dd_r:.4f}" if dd_r is not None else None,
        })
    return curve, abs(min_dd_usd), (abs(min_dd_r) if any_r else None)


def _profit_factor(nets: list[Decimal]) -> tuple[str | None, str]:
    if not nets:
        return None, "unavailable"
    gross_profit = sum((n for n in nets if n > 0), Decimal(0))
    gross_loss = sum((-n for n in nets if n < 0), Decimal(0))
    if gross_loss == 0:
        return (None, "no_losses") if gross_profit > 0 else (None, "unavailable")
    return f"{gross_profit / gross_loss:.2f}", "available"


def _avg_slippage(closed: list[dict]) -> tuple[str | None, str | None]:
    cents = [_dec(t["execution_quality"]["slippage_cents"]) for t in closed
             if t.get("execution_quality", {}).get("slippage_cents") is not None]
    r_vals = [_dec(t["execution_quality"]["slippage_r"]) for t in closed
              if t.get("execution_quality", {}).get("slippage_r") is not None]
    avg_c = f"{sum(cents, Decimal(0)) / len(cents):.2f}" if cents else None
    avg_r = f"{sum(r_vals, Decimal(0)) / len(r_vals):.4f}" if r_vals else None
    return avg_c, avg_r


def _discipline_slices(closed: list[dict]) -> list[dict]:
    buckets = {
        "followed_plan": [t for t in closed if t.get("discipline") == "followed_plan"],
        "widened_stop": [t for t in closed if t.get("discipline") in ("widened_stop", "widened_and_early")],
        "early_exit": [t for t in closed if t.get("discipline") in ("early_exit", "widened_and_early")],
        "deviated": [t for t in closed if t.get("discipline") in ("widened_stop", "early_exit", "widened_and_early")],
    }
    return [_slice_stat(k, _DISCIPLINE_LABELS[k], v) for k, v in buckets.items() if v]


def _grouped_slices(closed: list[dict], key_fn, order: tuple[str, ...], labels: dict[str, str]) -> list[dict]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for trade in closed:
        groups[key_fn(trade)].append(trade)
    return [_slice_stat(k, labels[k], groups[k]) for k in order if groups.get(k)]


def _build_summary(closed: list[dict], max_dd_usd: Decimal, max_dd_r: Decimal | None) -> dict:
    nets = [_dec(t["net_realized_usd"]) for t in closed]
    r_vals = [_dec(t["realized_r"]) for t in closed if t.get("realized_r") is not None]
    wins, losses = sum(1 for n in nets if n > 0), sum(1 for n in nets if n < 0)
    pf, pf_status = _profit_factor(nets)
    avg_slip_c, avg_slip_r = _avg_slippage(closed)
    return {
        "closed_trades": len(closed), "wins": wins, "losses": losses,
        "win_rate": f"{Decimal(wins) / len(closed):.4f}" if closed else None,
        "net_realized_usd": f"{sum(nets, Decimal(0)):.2f}",
        "profit_factor": pf, "profit_factor_status": pf_status,
        "expectancy_usd": f"{sum(nets, Decimal(0)) / len(closed):.2f}" if closed else None,
        "expectancy_r": f"{sum(r_vals, Decimal(0)) / len(r_vals):.4f}" if r_vals else None,
        "max_drawdown_usd": f"{max_dd_usd:.2f}",
        "max_drawdown_r": f"{max_dd_r:.4f}" if max_dd_r is not None else None,
        "avg_slippage_cents": avg_slip_c, "avg_slippage_r": avg_slip_r,
    }


def build_review_analytics(trades: list[dict]) -> dict:
    closed = sorted(
        [t for t in trades if t["status"] == "closed" and t.get("net_realized_usd") is not None],
        key=lambda t: (t.get("closed_at") or "", t["plan_id"]),
    )
    curve, max_dd_usd, max_dd_r = _build_equity_curve(closed)
    return {
        "summary": _build_summary(closed, max_dd_usd, max_dd_r),
        "equity_curve": curve,
        "discipline": _discipline_slices(closed),
        "by_posture": _grouped_slices(
            closed,
            lambda t: (t.get("journal") or {}).get("market_posture") or "unrecorded",
            _POSTURE_ORDER, _POSTURE_LABELS,
        ),
        "by_time_of_day": _grouped_slices(
            closed,
            lambda t: t.get("time_of_day") or "unknown",
            _TOD_ORDER, _TOD_LABELS,
        ),
    }
