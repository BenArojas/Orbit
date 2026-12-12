from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import math

from models.live_options import OptionEvidence, OptionFills, OptionLeg, OptionPosition, OptionQuote, OptionUnderlying
from models.tws_execution_assistant import QuoteSnapshot
from services.market_data_quality import ENTRY_ELIGIBLE_TYPES, QUOTE_MAX_AGE_SECONDS, quote_quality
from services.plan_values import ET, is_entry_role, number

_INVALID_FILL = "Executions do not match the registered option order."
_INVALID_ACCOUNT = "The submitted order and current broker account could not be matched."


def _quantity(fills):
    return sum((number(f["quantity"]) for f in fills), Decimal(0))


def _cash(fills):
    return sum((number(f["quantity"]) * number(f["price"]) for f in fills), Decimal(0))


def _fees(fills):
    try:
        if any(f["commission"]["currency"] != "USD" for f in fills):
            return None
        return sum((number(f["commission"]["amount"]) for f in fills), Decimal(0))
    except (KeyError, TypeError, ValueError):
        return None


def _spread_mixed_series(fills, legs):
    groups = defaultdict(list)
    for fill in fills:
        if not fill.get("executed_at"):
            raise ValueError("The combo and leg execution quantities conflict.")
        groups[(fill.get("perm_id") or fill.get("order_id"), fill["executed_at"])].append(fill)
    if len(groups) <= 1:
        raise ValueError("The combo and leg execution quantities conflict.")
    values = [_spread_executions(group, legs) for group in groups.values()]
    total_fees = sum((fees for _, _, fees in values), Decimal(0)) if all(fees is not None for _, _, fees in values) else None
    return sum((qty for qty, _, _ in values), Decimal(0)), sum((cash for _, cash, _ in values), Decimal(0)), total_fees


def _spread_executions(fills, legs):
    summaries = [f for f in fills if f.get("sec_type") == "BAG"]
    long = [f for f in fills if f.get("conid") == legs[0] and f.get("sec_type") != "BAG"]
    short = [f for f in fills if f.get("conid") == legs[1] and f.get("sec_type") != "BAG"]
    if len(summaries) + len(long) + len(short) != len(fills):
        raise ValueError(_INVALID_FILL)
    long_qty, short_qty = _quantity(long), _quantity(short)
    if summaries:
        units, debit = _quantity(summaries), _cash(summaries)
        if max(long_qty, short_qty) > units:
            return _spread_mixed_series(fills, legs)
        fees = _fees(summaries)
        if long_qty == short_qty == units:
            if abs(debit - (_cash(long) - _cash(short))) > Decimal("0.01") * units:
                raise ValueError("The combo debit conflicts with the leg executions.")
            if fees is None:
                fees = _fees(long + short)
        return units, debit, fees
    if long_qty != short_qty:
        raise ValueError("Only one leg matches the recorded executions.")
    return long_qty, _cash(long) - _cash(short), _fees(long + short)


def _order_fills(evidence, order, fills):
    payload = order["leg"]
    draft = evidence.draft
    expected = (draft.conid, draft.spread.short_conid) if draft.spread else (draft.conid,)
    spread = draft.instrument == "option_spread"
    if spread and (payload.get("sec_type") != "BAG" or tuple(payload.get("combo_conids") or ()) != expected):
        raise ValueError("Both option contracts could not be verified from the submitted combination.")
    if payload.get("conid") != draft.conid or (not spread and payload.get("sec_type") == "BAG"):
        raise ValueError(_INVALID_FILL)
    buying = is_entry_role(payload["role"])
    if payload["action"] != ("BUY" if buying else "SELL"):
        raise ValueError(_INVALID_FILL)
    for fill in fills:
        short = spread and fill.get("sec_type") != "BAG" and fill.get("conid") == expected[1]
        if fill.get("account") != evidence.account:
            raise ValueError(_INVALID_ACCOUNT)
        if fill.get("side") != ("BOT" if buying != short else "SLD"):
            raise ValueError(_INVALID_FILL)
        if number(fill["quantity"]) <= 0 or number(fill["quantity"]) % 1 or number(fill["price"]) < 0:
            raise ValueError(_INVALID_FILL)
    if spread:
        units, cash, fees = _spread_executions(fills, expected)
    elif all(f.get("conid") == draft.conid and f.get("sec_type") in {None, "OPT"} for f in fills):
        units, cash, fees = _quantity(fills), _cash(fills), _fees(fills)
    else:
        raise ValueError(_INVALID_FILL)
    if units > number(payload["quantity"]) or (units and buying and cash <= 0):
        raise ValueError(_INVALID_FILL)
    if units and payload["role"] == "option_exit" and cash / units < number(payload["price"]):
        raise ValueError("Recorded exit proceeds do not meet the registered limit credit.")
    return buying, units, cash, fees


def reconcile_option_fills(evidence: OptionEvidence) -> OptionFills:
    result = OptionFills()
    if not evidence.account:
        return OptionFills(reason=_INVALID_ACCOUNT)
    account_hash = sha256(evidence.account.encode()).hexdigest()
    groups, seen = defaultdict(list), {}
    for fill in evidence.fills:
        execution_id = fill.get("execution_id")
        if not execution_id or (execution_id in seen and seen[execution_id] != fill):
            return OptionFills(reason=_INVALID_FILL)
        if execution_id not in seen:
            seen[execution_id] = fill
            groups[fill.get("order_ref")].append(fill)
    try:
        for ref, order in evidence.orders.items():
            if order["account_hash"] != account_hash:
                return OptionFills(reason=_INVALID_ACCOUNT)
            buying, units, cash, fees = _order_fills(evidence, order, groups[ref])
            if buying:
                result.bought += units
                result.debit += cash
            else:
                result.sold += units
                result.proceeds += cash
            result.fees = result.fees + fees if result.fees is not None and fees is not None else None
        if result.sold > result.bought or groups.keys() - evidence.orders.keys():
            return OptionFills(reason=_INVALID_FILL)
    except (ValueError, KeyError, TypeError) as exc:
        return OptionFills(reason=str(exc) if type(exc) is ValueError else _INVALID_FILL)
    return result


def reconciled_exit_units(evidence: OptionEvidence, order_ref: str) -> Decimal | None:
    order = evidence.orders.get(order_ref)
    if not order or not evidence.account or sha256(evidence.account.encode()).hexdigest() != order["account_hash"]:
        return None
    by_id = {}
    for fill in evidence.fills:
        if fill.get("order_ref") != order_ref:
            continue
        execution_id = fill.get("execution_id")
        if not execution_id or (execution_id in by_id and by_id[execution_id] != fill):
            return None
        by_id[execution_id] = fill
    try:
        buying, units, _, _ = _order_fills(evidence, order, list(by_id.values()))
        return None if buying else units
    except (ValueError, KeyError, TypeError):
        return None


def _option_quote(quote: QuoteSnapshot | None, now) -> OptionQuote:
    if quote is None:
        return OptionQuote()
    quality = quote_quality(quote.received_at, quote.market_data_type, quote.bid, quote.ask, now=now)
    middle = (number(quote.bid) + number(quote.ask)) / 2 if quality["entry_data_eligible"] else None
    return OptionQuote(price=middle, method="midpoint" if middle is not None else None, source=quote.market_data_type,
                       age_seconds=quality["age_seconds"], received_at=quality["received_at"],
                       greeks=quote.greeks if middle is not None else None)


def _leg_identity(evidence, conid, side, saved_strike=None):
    draft = evidence.draft
    meta = evidence.contracts.get(conid, {})
    rows = [p for p in evidence.holdings if p.conid == conid and p.position]
    own = rows[0] if len(rows) == 1 and rows[0].account == evidence.account and evidence.account else None
    qty = number(own.position) if own else (Decimal(0) if evidence.account and not rows else None)
    observed_expiry = str(meta.get("expiry") or (own.expiry if own else "") or "")[:8]
    right = meta.get("right") or (own.right if own else None)
    strike = meta.get("strike") if meta.get("strike") is not None else (own.strike if own else None)
    leg = OptionLeg(conid=conid, side=side, quantity=qty, strike=saved_strike,
                    right=draft.spread.right if draft.spread else right,
                    expiry=draft.spread.expiry if draft.spread else (observed_expiry or None), quote=OptionQuote())
    try:
        multipliers = {number(m) for m in [meta.get("multiplier"), own.multiplier if own else None] if m is not None}
        leg_strike = number(strike) if strike is not None else None
        broker_strike = number(own.strike) if own and own.strike is not None else None
    except ValueError:
        multipliers, leg_strike, broker_strike = set(), None, None
    leg.strike = saved_strike or leg_strike
    if multipliers != {Decimal(100)} or (own and own.sec_type != "OPT") or (meta and meta.get("secType") != "OPT"):
        return leg, "The broker could not verify the option contract or multiplier."
    broker_identity = (str(own.expiry or "")[:8], own.right, broker_strike) if own else ()
    metadata_identity = (observed_expiry, right, leg_strike)
    expected = (draft.spread.expiry, draft.spread.right, saved_strike) if draft.spread else metadata_identity
    if meta.get("conid", conid) != conid or any(
        a and b and a != b for identity in (metadata_identity, broker_identity) for a, b in zip(identity, expected)
    ):
        return leg, "The broker contract metadata conflicts with the position or saved legs."
    leg.quote = _option_quote(evidence.quotes.get(conid), evidence.now)
    return leg, None


def _position_state(evidence, fills, legs, leg_error):
    units = fills.bought - fills.sold
    held = [leg.quantity for leg in legs]
    target = [units, -units] if len(legs) == 2 else [units]
    if evidence.account is None:
        return "disconnected_at_broker", None, fills.reason
    if evidence.ownership_reason:
        return "check_positions", None, evidence.ownership_reason
    if fills.reason:
        return "check_positions", None, fills.reason
    if held != target:
        if len(legs) == 2 and units > 0 and sum(live == expected for live, expected in zip(held, target)) == 1:
            return "check_positions", None, "Only one leg matches the broker positions."
        return "check_positions", None, "Signed broker quantities do not match the registered executions."
    if units > 0:
        if leg_error:
            return "check_positions", None, leg_error
        return "open", units, None
    return ("closed" if fills.bought > 0 or not evidence.has_working_entry else "armed"), units, None


def _underlying(evidence):
    draft = evidence.draft
    saved = draft.option_anchor or draft.spread
    if not saved:
        return None
    conid = saved.underlying_conid
    meta = evidence.contracts.get(conid, {})
    raw_quote = evidence.quotes.get(conid) if meta.get("secType") in {"STK", "IND"} and meta.get("conid", conid) == conid else None
    quote = _option_quote(raw_quote, evidence.now)
    if raw_quote and raw_quote.last and math.isfinite(raw_quote.last) and quote.source in ENTRY_ELIGIBLE_TYPES and (
        quote.age_seconds is not None and 0 <= quote.age_seconds <= QUOTE_MAX_AGE_SECONDS and raw_quote.last > 0
    ):
        quote.price, quote.method = number(raw_quote.last), "last"
    return OptionUnderlying(conid=conid, symbol=saved.underlying_symbol, quote=quote,
                            asset_type={"STK": "stock", "IND": "index"}.get(meta.get("secType")))


def _days_remaining(expiry, now):
    if expiry is None:
        return None
    try:
        return (datetime.strptime(expiry, "%Y%m%d").date() - now.astimezone(ET).date()).days
    except ValueError:
        return None


def reconcile_option(evidence: OptionEvidence) -> OptionPosition:
    draft = evidence.draft
    sp = draft.spread
    long, error = _leg_identity(evidence, draft.conid, "long", sp.long_strike if sp else None)
    legs = [long]
    if sp:
        short, short_error = _leg_identity(evidence, sp.short_conid, "short", sp.short_strike)
        legs.append(short)
        error = error or short_error
    fills = reconcile_option_fills(evidence)
    state, qty, reason = _position_state(evidence, fills, legs, error)
    multiplier = None if error else Decimal(100)
    debit = fills.debit / fills.bought if fills.bought > 0 else None
    cost = debit * qty * multiplier if debit is not None and qty is not None and multiplier is not None else None
    realized = (
        (fills.proceeds - debit * fills.sold) * multiplier
        if fills.sold > 0 and qty is not None and multiplier is not None and debit is not None else None
    )
    sources = [leg.quote.source for leg in legs]
    source = "delayed" if "delayed" in sources else sources[0] if len(set(sources)) == 1 else "partial"
    mark = pnl = None
    if state == "open" and all(leg.quote.price is not None for leg in legs):
        mark = long.quote.price - legs[-1].quote.price if sp else long.quote.price
        if sp and not 0 <= mark <= abs(sp.long_strike - sp.short_strike):
            mark = None
        if mark is not None:
            pnl = (mark - debit) * qty * multiplier
    if state == "open" and mark is None:
        reason = "Waiting for a fresh two-sided option quote."
    underlying = _underlying(evidence)
    symbol = underlying.symbol if underlying else evidence.contracts.get(draft.conid, {}).get("symbol")
    return OptionPosition(kind=draft.instrument, symbol=symbol or str(draft.conid), state=state, quantity=qty,
                          entered=fills.bought, exited=fills.sold, entry_limit=draft.entry, entry_debit=debit, entry_cost=cost,
                          open_pnl=pnl, realized_pnl=realized, mark=mark, multiplier=multiplier, fees=fills.fees, expiry=long.expiry,
                          days_to_expiry=_days_remaining(long.expiry, evidence.now),
                          underlying=underlying, levels=draft.option_anchor, legs=legs, quote_source=source,
                          attention_reason=reason)
