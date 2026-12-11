"""Pure holdings and working-order views for the Phase 6 Live snapshot."""
from collections.abc import Mapping
from decimal import Decimal

from services.live_order_roles import classify_working_order, describe_order, parse_dte
from services.plan_values import number


def working_orders_view(raw_open_orders, all_orbit_refs, held_quantities: Mapping[int, float]):
    working_orders = []
    protect_stop_by_conid: dict[int, float] = {}
    for o in raw_open_orders:
        if o.order_ref in all_orbit_refs:
            continue
        kind = classify_working_order(o, held_quantities)
        if kind == "protect" and o.stop_price is not None:
            protect_stop_by_conid[o.conid] = o.stop_price
        working_orders.append({
            "order_id": o.order_id,
            "conid": o.conid,
            "symbol": o.symbol,
            "side": o.side,
            "quantity": o.quantity,
            "order_type": o.order_type,
            "lmt_price": o.lmt_price,
            "stop_price": o.stop_price,
            "status": o.status,
            "kind": kind,
            "description": describe_order(o),
            "requires_hold": kind == "protect",
        })
    return working_orders, protect_stop_by_conid


def unmatched_position_change(pos, orbit_tracked_quantity):
    if Decimal(str(pos.position)) == orbit_tracked_quantity:
        return None
    return {
        "conid": pos.conid, "symbol": pos.symbol,
        "broker_quantity": str(pos.position),
        "orbit_tracked_quantity": str(orbit_tracked_quantity),
        "message": f"{pos.symbol} broker position ({pos.position}) differs from Orbit's log ({orbit_tracked_quantity}). A fill or change occurred outside Orbit.",
    }


def holding_values(pos):
    sec_type = pos.sec_type or "STK"
    is_option = sec_type == "OPT"
    mult = Decimal(str(pos.multiplier or ("100" if is_option else "1")))
    qty = Decimal(str(pos.position))
    avg = Decimal(str(pos.avg_cost)) / mult if (is_option and pos.avg_cost > 0 and mult > 0) else Decimal(str(pos.avg_cost))
    mkt_px = Decimal(str(pos.market_price)) if pos.market_price is not None else None
    mkt_val = Decimal(str(pos.market_value)) if pos.market_value is not None else (
        (mkt_px * qty * mult) if mkt_px is not None else None
    )
    unreal = Decimal(str(pos.unrealized_pnl)) if pos.unrealized_pnl is not None else (
        ((mkt_px - avg) * qty * mult) if mkt_px is not None else None
    )
    cost_basis = abs(avg * qty * mult)
    unreal_pct = float((unreal / cost_basis) * 100) if (unreal is not None and cost_basis > 0) else None
    return {"sec_type": sec_type, "is_option": is_option, "mult": mult, "qty": qty, "avg": avg,
            "mkt_px": mkt_px, "mkt_val": mkt_val, "unreal": unreal, "unreal_pct": unreal_pct}


def holding_row(pos, vals, *, is_orbit, stop_px, vs_spy, today_et, protect_presets=None):
    is_option = vals["is_option"]
    dte = parse_dte(pos.expiry, today_et) if is_option else None
    protection_status = (
        "option_defined_risk" if is_option
        else "protected" if stop_px is not None
        else "no_stop"
    )
    label = (
        f"{pos.symbol} ${pos.strike:g} {'call' if pos.right == 'C' else 'put'}"
        if is_option and pos.strike is not None and pos.right
        else pos.symbol
    )
    mkt_px, mkt_val, unreal = vals["mkt_px"], vals["mkt_val"], vals["unreal"]
    unreal_pct, mult = vals["unreal_pct"], vals["mult"]
    return {
        "conid": pos.conid,
        "symbol": pos.symbol,
        "label": label,
        "sec_type": vals["sec_type"],
        "is_option": is_option,
        "is_orbit": is_orbit,
        "quantity": float(pos.position),
        "avg_cost": f"{vals['avg']:.2f}",
        "market_price": f"{mkt_px:.2f}" if mkt_px is not None else None,
        "market_value": f"{mkt_val:.2f}" if mkt_val is not None else None,
        "unrealized_pnl": f"{unreal:.2f}" if unreal is not None else None,
        "unrealized_pct": round(unreal_pct, 2) if unreal_pct is not None else None,
        "daily_pnl": f"{Decimal(str(pos.daily_pnl)):.2f}" if pos.daily_pnl is not None else None,
        "vs_spy_3m": vs_spy,
        "expiry": pos.expiry,
        "dte": dte,
        "right": pos.right,
        "strike": pos.strike,
        "multiplier": str(mult),
        "at_risk_value": f"{mkt_val:.2f}" if (is_option and vals["qty"] > 0 and mkt_val is not None) else None,
        "protection_status": protection_status,
        "stop_price": f"{Decimal(str(stop_px)):.2f}" if stop_px is not None else None,
        "protect_presets": protect_presets or [],
    }


def account_summary_base(has_positions, invested_total, day_pnl_total, has_day_pnl):
    return {"cash": None, "buying_power": None, "account_value": None,
            "invested": f"{invested_total:.2f}" if has_positions else None,
            "day_pnl": f"{day_pnl_total:.2f}" if has_day_pnl else None,
            "total_open_risk_at_stops": "0.00",
            "total_open_risk_pct": None,
            "freshness": "unknown"}


def apply_account_snapshot(account_summary, snap):
    summary = snap.get("summary", {})
    account_summary["freshness"] = snap.get("summary_freshness", "unknown")
    for src, dst in (("TotalCashValue", "cash"), ("BuyingPower", "buying_power"), ("NetLiquidation", "account_value")):
        val = summary.get(src, {}).get("value")
        if val is not None:
            account_summary[dst] = f"{number(val):.2f}"
