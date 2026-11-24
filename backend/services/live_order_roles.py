"""Pure live order-role classification and tick rounding."""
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


def classify_working_order(order, held_long_conids: set[int]) -> str:
    if order.side == "SELL" and order.order_type in {"STP", "STP LMT", "TRAIL", "TRAIL LIMIT"} and order.conid in held_long_conids:
        return "protect"
    return "entry"


def describe_order(order) -> str:
    if order.order_type in {"STP", "STP LMT"} and order.stop_price is not None:
        return f"Stop: {order.side.lower()} {int(order.quantity)} at ${Decimal(str(order.stop_price)):.2f}"
    if order.lmt_price is not None:
        return f"{order.side.capitalize()} {int(order.quantity)} at ${Decimal(str(order.lmt_price)):.2f} limit"
    return f"{order.side.capitalize()} {int(order.quantity)} {order.order_type}"
