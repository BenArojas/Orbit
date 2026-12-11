"""Pure live order-role classification and tick rounding."""
from collections.abc import Mapping
from datetime import date
from decimal import Decimal, ROUND_HALF_UP


def qtick(value: Decimal, tick: Decimal) -> Decimal:
    return (value / tick).quantize(Decimal(1), rounding=ROUND_HALF_UP) * tick


def is_stop_role(role: str) -> bool:
    return role.endswith("_stop")


def is_target_role(role: str) -> bool:
    return role.endswith("_target")


def parse_dte(expiry: str | None, today: date) -> int | None:
    if not expiry or len(expiry) < 8:
        return None
    try:
        exp_date = date(int(expiry[:4]), int(expiry[4:6]), int(expiry[6:8]))
    except ValueError:
        return None
    return (exp_date - today).days


def classify_working_order(order, held_quantities: Mapping[int, float]) -> str:
    if order.order_type not in {"STP", "STP LMT", "TRAIL", "TRAIL LIMIT"}:
        return "entry"
    quantity = held_quantities.get(order.conid, 0)
    closing_side = "SELL" if quantity > 0 else "BUY" if quantity < 0 else None
    return "protect" if closing_side is not None and order.side == closing_side else "entry"


def describe_order(order) -> str:
    if order.order_type in {"STP", "STP LMT"} and order.stop_price is not None:
        return f"Stop: {order.side.lower()} {int(order.quantity)} at ${Decimal(str(order.stop_price)):.2f}"
    if order.lmt_price is not None:
        return f"{order.side.capitalize()} {int(order.quantity)} at ${Decimal(str(order.lmt_price)):.2f} limit"
    return f"{order.side.capitalize()} {int(order.quantity)} {order.order_type}"
