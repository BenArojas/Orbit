"""Deterministic plan sizing, session bounds, and broker package construction."""
from datetime import timedelta

from models.plan_engine import PlanDraft
from services.plan_values import ET
from services.session_clock_cache import cached_session_bounds


def sizing(draft: PlanDraft, tick):
    prices = [draft.entry, *draft.targets, *([draft.stop] if draft.stop else []), *([draft.trigger] if draft.trigger else [])]
    _validate_tick(prices, tick)
    if draft.instrument == "option":
        return _position_sizing(draft.entry * 100, draft.entry * 100, draft.risk_budget, "Full premium before fees")
    if draft.instrument == "option_spread" and draft.spread is not None:
        return _spread_sizing(draft)
    return _stock_sizing(draft.entry, draft.stop, draft.risk_budget)


def _spread_sizing(draft: PlanDraft):
    from domain.option_pricing import vertical_spread_metrics
    sp = draft.spread
    m = vertical_spread_metrics(
        long_strike=sp.long_strike,
        short_strike=sp.short_strike,
        net_debit=draft.entry,
        right=sp.right,
        risk_budget=draft.risk_budget,
    )
    return {
        "quantity": m["contracts"],
        "unit_risk": str(m["unit_risk"]),
        "planned_risk": str(m["max_loss"]),
        "notional": str(m["max_loss"]),
        "max_profit": str(m["max_profit"]),
        "spread_width": str(m["spread_width"]),
        "breakeven": str(m["breakeven"]),
        "risk_description": "Defined-risk vertical debit spread (max loss = net debit x 100 x contracts, before fees)",
    }


def chart_stock_sizing(entry, stop, risk_budget, tick, *, direction: str = "long"):
    if direction == "short":
        if stop <= entry:
            raise ValueError("The stop must be above the entry for a short plan.")
    elif stop >= entry:
        raise ValueError("The stop must be below the entry.")
    _validate_tick([entry, stop], tick)
    return _stock_sizing(entry, stop, risk_budget)


def _validate_tick(prices, tick):
    if tick <= 0:
        raise ValueError("Missing broker tick size")
    if any(price % tick for price in prices):
        raise ValueError("Prices must align to the broker tick size")


def _stock_sizing(entry, stop, risk_budget):
    return _position_sizing(entry, abs(entry - stop), risk_budget, "Price-to-stop risk; gaps, slippage and fees may increase the loss")


def _position_sizing(unit_cost, unit_risk, risk_budget, description):
    quantity = int(risk_budget // unit_risk)
    return {"quantity": quantity, "unit_risk": str(unit_risk), "planned_risk": str(unit_risk * quantity),
            "notional": str(unit_cost * quantity), "risk_description": description}


def session_bounds(now):
    return cached_session_bounds(now)


def _entry_template(draft, expires):
    tif = "GTD" if expires else "DAY"
    entry_action = "SELL" if draft.direction == "short" else "BUY"
    tpl = {"action": entry_action, "order_type": "STP LMT" if draft.trigger else "LMT", "limit": str(draft.entry),
           "trigger": str(draft.trigger) if draft.trigger else None, "tif": tif,
           "expires_at": expires.isoformat() if expires else None}
    if draft.execution_style != "standard":
        tpl["execution_style"] = draft.execution_style
    return tpl


def _lot_legs(base, i, amount, target, entry, draft):
    parent = f"lot{i}_entry"
    exit_action = "BUY" if draft.direction == "short" else "SELL"
    legs = [{**entry, "role": parent, "order_ref": base + ":" + parent, "quantity": amount, "transmit": False}]
    for role, order_type, price in (("target", "LMT", target), ("stop", "STP", draft.stop)):
        name = f"lot{i}_{role}"
        legs.append({"role": name, "order_ref": base + ":" + name, "action": exit_action, "order_type": order_type,
                     "quantity": amount, "price": str(price), "parent_role": parent, "tif": "GTC",
                     "transmit": role == "stop" and draft.horizon != "intraday"})
    return legs


def _time_exit_leg(base, i, amount, parent, now, *, exit_action: str = "SELL"):
    bounds = session_bounds(now)
    if bounds is None:
        raise ValueError("No regular session for an intraday package")
    # Early closes use five minutes before that session's actual close.
    exit_at = bounds[1] - timedelta(minutes=5)
    name = f"lot{i}_time"
    return {"role": name, "order_ref": base + ":" + name, "action": exit_action, "order_type": "MKT",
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
    if draft.instrument in ("option", "option_spread"):
        return [{**entry, "role": "entry", "order_ref": base + ":entry", "quantity": quantity, "transmit": True}]
    lots = [quantity] if len(draft.targets) == 1 else [quantity // 2, quantity - quantity // 2]
    legs = []
    for i, (amount, target) in enumerate(zip(lots, draft.targets)):
        if not amount:
            continue
        parent = f"lot{i}_entry"
        legs.extend(_lot_legs(base, i, amount, target, entry, draft))
        if draft.horizon == "intraday":
            exit_action = "BUY" if draft.direction == "short" else "SELL"
            legs.append(_time_exit_leg(base, i, amount, parent, now, exit_action=exit_action))
    return legs
