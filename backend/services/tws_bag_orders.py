"""Atomic IBKR BAG vertical debit spread contract & order builder."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from ib_async import ComboLeg, Contract, Order

from services.tws_errors import TwsPlaceOrderGuardError


def validate_bag_spread_package(metadata: dict, legs: list[dict]) -> None:
    """Enforce strictly capped-risk long vertical debit spread invariants."""
    if len(legs) != 1:
        raise TwsPlaceOrderGuardError("option_brackets_unsupported")
    leg = legs[0]
    if (
        leg.get("action") != "BUY"
        or leg.get("order_type") != "LMT"
        or leg.get("parent_role") is not None
        or leg.get("time_condition") is not None
        or leg.get("execution_style") == "midprice"
    ):
        raise TwsPlaceOrderGuardError("option_brackets_unsupported")
    combo = metadata.get("combo_legs")
    if not isinstance(combo, list) or len(combo) != 2:
        raise TwsPlaceOrderGuardError("unsupported_instrument")
    actions = {c.get("action") for c in combo}
    if actions != {"BUY", "SELL"}:
        raise TwsPlaceOrderGuardError("unsupported_instrument")
    if metadata.get("currency") != "USD":
        raise TwsPlaceOrderGuardError("unsupported_instrument")


def build_bag_contract(metadata: dict) -> Contract:
    """Build an IBKR BAG Contract with SMART-routed ComboLegs."""
    combo_legs = [
        ComboLeg(
            conId=int(leg["conid"]),
            ratio=int(leg.get("ratio", 1)),
            action=str(leg["action"]),
            exchange=str(leg.get("exchange") or "SMART"),
        )
        for leg in metadata["combo_legs"]
    ]
    return Contract(
        symbol=str(metadata.get("symbol") or ""),
        secType="BAG",
        exchange="SMART",
        currency="USD",
        comboLegs=combo_legs,
    )


def build_bag_limit_order(account: str, order_id: int, leg: dict) -> Order:
    """Build an atomic BUY LMT order for a vertical debit spread."""
    order = Order(
        account=account,
        orderId=order_id,
        action="BUY",
        orderType="LMT",
        lmtPrice=float(leg["limit"]),
        totalQuantity=float(leg["quantity"]),
        tif=str(leg["tif"]),
        transmit=bool(leg.get("transmit", True)),
        outsideRth=False,
        orderRef=str(leg["order_ref"]),
    )
    if leg.get("tif") == "GTD" and leg.get("expires_at"):
        eastern = ZoneInfo("America/New_York")
        expires = datetime.fromisoformat(leg["expires_at"]).astimezone(eastern)
        order.goodTillDate = expires.strftime("%Y%m%d %H:%M:%S US/Eastern")
    style = leg.get("execution_style") or "standard"
    if style in ("adaptive_normal", "adaptive_urgent"):
        from ib_async import TagValue
        order.algoStrategy = "Adaptive"
        order.algoParams = [TagValue("adaptivePriority", "Urgent" if style == "adaptive_urgent" else "Normal")]
    return order
