"""Atomic IBKR BAG vertical debit spread contract & order builder."""
from __future__ import annotations

import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

from ib_async import ComboLeg, Contract, Order

from services.tws_errors import TwsPlaceOrderGuardError

_DIRECT_OPTION_EXCHANGES = (
    "CBOE", "CBOE2", "ISE", "BOX", "PHLX", "AMEX", "ARCA", "BATS", "NASDAQOM", "MIAX", "PEARL", "EMERALD", "MEMX",
)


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


async def _direct_exchanges(adapter, conid):
    query = Contract(conId=conid, secType="OPT", exchange="SMART", currency="USD")
    details = await adapter._await_data(adapter._ib.reqContractDetailsAsync(query))
    matched = [detail for detail in details if detail.contract.conId == conid and detail.contract.secType == "OPT"
               and detail.contract.currency == "USD" and detail.contract.multiplier == "100"]
    if len(matched) != 1:
        return set()
    values = str(matched[0].validExchanges or "").upper().split(",")
    return {value.strip() for value in values}


async def managed_option_exit_exchange(adapter, expected_account: str, contract_ids: list[int]) -> str:
    if adapter.assert_paper_identity() != expected_account:
        raise TwsPlaceOrderGuardError("account_mismatch")
    if len(contract_ids) == 1:
        return "SMART"
    if len(contract_ids) != 2 or len(set(contract_ids)) != 2:
        raise TwsPlaceOrderGuardError("unsupported_instrument")
    long, short = await asyncio.gather(*(_direct_exchanges(adapter, cid) for cid in contract_ids))
    if adapter.assert_paper_identity() != expected_account:
        raise TwsPlaceOrderGuardError("account_mismatch")
    route = next((exchange for exchange in _DIRECT_OPTION_EXCHANGES if exchange in long and exchange in short), None)
    if route is None:
        raise TwsPlaceOrderGuardError("no_common_direct_option_exchange")
    return route


def build_managed_option_contract(record: dict) -> Contract:
    ids = record["contract_ids"]
    exchange = record["exchange"]
    if len(ids) == 1 and exchange == "SMART":
        return Contract(conId=ids[0], secType="OPT", exchange="SMART", currency="USD")
    if len(ids) != 2 or len(set(ids)) != 2 or exchange not in _DIRECT_OPTION_EXCHANGES:
        raise TwsPlaceOrderGuardError("no_common_direct_option_exchange")
    return Contract(symbol=record["symbol"], secType="BAG", currency="USD", exchange=exchange, comboLegs=[
        ComboLeg(conId=ids[0], ratio=1, action="BUY", exchange=exchange),
        ComboLeg(conId=ids[1], ratio=1, action="SELL", exchange=exchange),
    ])
