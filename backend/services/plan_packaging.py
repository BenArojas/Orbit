"""Deterministic plan sizing, session bounds, and broker package construction."""
from datetime import timedelta

import exchange_calendars as xcals

from models.plan_engine import PlanDraft
from services.plan_values import ET


def sizing(draft: PlanDraft, tick):
    if tick <= 0:
        raise ValueError("Missing broker tick size")
    prices = [draft.entry, *draft.targets, *([draft.stop] if draft.stop else []), *([draft.trigger] if draft.trigger else [])]
    if any(price % tick for price in prices):
        raise ValueError("Prices must align to the broker tick size")
    unit_risk = draft.entry * 100 if draft.instrument == "option" else draft.entry - draft.stop
    quantity = int(draft.risk_budget // unit_risk)
    return {"quantity": quantity, "unit_risk": str(unit_risk), "planned_risk": str(unit_risk * quantity),
            "notional": str(draft.entry * quantity * (100 if draft.instrument == "option" else 1)),
            "risk_description": "Full premium before fees" if draft.instrument == "option" else "Price-to-stop risk; gaps, slippage and fees may increase the loss"}


def session_bounds(now):
    if now.tzinfo is None:
        raise ValueError("An aware UTC clock is required")
    calendar = xcals.get_calendar("XNYS")
    day = now.astimezone(ET).date()
    if not calendar.is_session(day):
        return None
    return (calendar.session_open(day).to_pydatetime(), calendar.session_close(day).to_pydatetime())


def _entry_template(draft, expires):
    tif = "GTD" if expires else "DAY"
    return {"action": "BUY", "order_type": "STP LMT" if draft.trigger else "LMT", "limit": str(draft.entry),
            "trigger": str(draft.trigger) if draft.trigger else None, "tif": tif,
            "expires_at": expires.isoformat() if expires else None}


def _lot_legs(base, i, amount, target, entry, draft):
    parent = f"lot{i}_entry"
    legs = [{**entry, "role": parent, "order_ref": base + ":" + parent, "quantity": amount, "transmit": False}]
    for role, order_type, price in (("target", "LMT", target), ("stop", "STP", draft.stop)):
        name = f"lot{i}_{role}"
        legs.append({"role": name, "order_ref": base + ":" + name, "action": "SELL", "order_type": order_type,
                     "quantity": amount, "price": str(price), "parent_role": parent, "tif": "GTC",
                     "transmit": role == "stop" and draft.horizon != "intraday"})
    return legs


def _time_exit_leg(base, i, amount, parent, now):
    bounds = session_bounds(now)
    if bounds is None:
        raise ValueError("No regular session for an intraday package")
    # Early closes use five minutes before that session's actual close.
    exit_at = bounds[1] - timedelta(minutes=5)
    name = f"lot{i}_time"
    return {"role": name, "order_ref": base + ":" + name, "action": "SELL", "order_type": "MKT",
            "quantity": amount, "parent_role": parent, "tif": "GTC", "transmit": True,
            "time_condition": exit_at.astimezone(ET).strftime("%Y%m%d %H:%M:%S US/Eastern")}


def package(plan, size, *, now):
    draft = PlanDraft.model_validate(plan["draft"])
    base = f"ORBIT:P2:{plan['id']}:{plan['revision']}"
    quantity = size["quantity"]
    if not quantity:
        return []
    expires = draft.entry_expires_at
    if draft.horizon == "intraday":
        bounds = session_bounds(now)
        if bounds is None:
            raise ValueError("No regular session for an intraday package")
        deadline = bounds[1] - timedelta(minutes=5)
        expires = min(expires, deadline) if expires else deadline
    entry = _entry_template(draft, expires)
    if draft.instrument == "option":
        return [{**entry, "role": "entry", "order_ref": base + ":entry", "quantity": quantity, "transmit": True}]
    lots = [quantity] if len(draft.targets) == 1 else [quantity // 2, quantity - quantity // 2]
    legs = []
    for i, (amount, target) in enumerate(zip(lots, draft.targets)):
        if not amount:
            continue
        parent = f"lot{i}_entry"
        legs.extend(_lot_legs(base, i, amount, target, entry, draft))
        if draft.horizon == "intraday":
            legs.append(_time_exit_leg(base, i, amount, parent, now))
    return legs
