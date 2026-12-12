import asyncio
from collections import defaultdict
from hashlib import sha256
import json
from typing import TYPE_CHECKING

from domain.option_positions import reconcile_option, reconcile_option_fills, reconciled_exit_units
from exceptions import IBKRError
from models.live_options import OptionEvidence, OptionExitScope, OptionPosition
from models.plan_engine import PlanDraft
from services.plan_values import is_entry_role, number
from services.plan_store import PlanConflict
from services.tws_account_scope import verify_trading_identity
from services.tws_errors import TwsPlaceOrderGuardError

if TYPE_CHECKING:
    from services.plan_engine import PlanEngine

_OPTION_TYPES = {"OPT", "FOP", "BAG"}
_COMBO_CONIDS = {0, 28812380}
_UNKNOWN_COMBO = "An option combination has unresolved contract ownership. Check positions at IBKR."
_SHARED_OPTION = "This option contract has ambiguous ownership. Check positions at IBKR."
_SPREAD_EXIT = "Close both spread legs together at IBKR."
_OTHER_ACCOUNT = "The broker account does not match the submitted order binding."


def _account(adapter) -> str | None:
    try:
        return verify_trading_identity(adapter)
    except TwsPlaceOrderGuardError:
        return None


def _record_positions(scope, positions):
    by_contract = defaultdict(list)
    for position in positions:
        if position.position:
            by_contract[position.conid].append(position)
            if getattr(position, "sec_type", None) in _OPTION_TYPES:
                scope.option_contracts.add(position.conid)
        if getattr(position, "sec_type", None) == "BAG" and position.position:
            scope.blocked_contracts[position.conid] = _UNKNOWN_COMBO
            scope.option_scope_reason = _UNKNOWN_COMBO
    for conid, rows in by_contract.items():
        accounts = {getattr(p, "account", None) for p in rows}
        allowed_accounts = {scope.account} if conid in scope.option_contracts else {scope.account, None}
        if scope.account and len(rows) == 1 and accounts <= allowed_accounts:
            scope.signed_positions[conid] = number(rows[0].position)
            if accounts == {scope.account}:
                scope.verified_position_accounts.add(conid)
        else:
            scope.blocked_contracts[conid] = "The broker position could not be verified for this account."
    return by_contract


def _spread_legs(draft, packages, fills, orders):
    combo_pairs = [tuple(p.get("combo_conids") or ()) for p in packages if p.get("sec_type") == "BAG"]
    saved = draft.get("spread") or {}
    saved_pair = (saved.get("long_conid"), saved.get("short_conid"))
    if combo_pairs and all(pair == combo_pairs[0] for pair in combo_pairs):
        bound = combo_pairs[0]
    else:
        bound = ()
    confirmed = (
        len(bound) == 2 and len(set(bound)) == 2
        and bound[0] == draft.get("conid")
        and (not saved or bound == saved_pair)
    )
    contract_ids = {
        conid for conid in (
            draft.get("conid"), *saved_pair, *(p.get("conid") for p in packages),
            *(conid for pair in combo_pairs for conid in pair),
            *(f.get("conid") for f in fills if f.get("sec_type") != "BAG"),
            *(getattr(o, "conid", None) for o in orders),
        ) if isinstance(conid, int) and conid > 0 and conid not in _COMBO_CONIDS
    }
    return bound if confirmed else (), contract_ids


def _verified_unfilled_orders(scope, orders, rows, packages):
    entry_refs = {row["order_ref"]: package for row, package in zip(rows, packages)
                  if package.get("sec_type") == "BAG" and is_entry_role(package.get("role", ""))}
    return bool(orders) and all(
        o.order_ref in entry_refs and getattr(o, "account", scope.account) in {None, scope.account}
        and (getattr(o, "conid", None) in _COMBO_CONIDS or getattr(o, "sec_type", None) == "BAG")
        and o.side == entry_refs[o.order_ref].get("action")
        and number(o.quantity) == number(entry_refs[o.order_ref]["quantity"])
        and not getattr(o, "filled", 0)
        and o.status.casefold() in {"submitted", "presubmitted", "pendingsubmit", "apipending"}
        for o in orders
    )


def _record_spread(scope, plan_id, draft, rows, packages, fills, orders, positions, bound_account):
    pair, conids = _spread_legs(draft, packages, fills, orders)
    held = conids & positions.keys()
    reason = _SPREAD_EXIT
    if not bound_account or any(f.get("account") != scope.account for f in fills):
        reason = f"{_OTHER_ACCOUNT} {_SPREAD_EXIT}"
    elif not pair or conids != set(pair):
        reason = f"Spread contract bindings need reconciliation. {_SPREAD_EXIT}"
    elif held:
        long_qty, short_qty = (scope.signed_positions.get(conid, 0) for conid in pair)
        if long_qty <= 0 or short_qty != -long_qty:
            reason = f"Spread leg quantities need reconciliation. {_SPREAD_EXIT}"
    scope.spread_plans.add(plan_id)
    scope.blocked_plans[plan_id] = reason
    scope.option_contracts.update(conids)
    if not (held or orders) and fills and reason == _SPREAD_EXIT and plan_id in scope.position_evidence:
        settled = reconcile_option_fills(scope.position_evidence[plan_id])
        if not settled.reason and settled.bought == settled.sold:
            return
    if not (held or fills or orders):
        return
    if len(conids) < 2:
        scope.option_scope_reason = _UNKNOWN_COMBO
    scope.spread_contracts.update(conids)
    for conid in conids:
        scope.spread_owners.setdefault(conid, set()).add(plan_id)
    scope.blocked_contracts.update(dict.fromkeys(conids, reason))
    if reason == _SPREAD_EXIT and not (fills or held) and _verified_unfilled_orders(scope, orders, rows, packages):
        scope.unfilled_spreads[plan_id] = [(o.order_id, o.order_ref) for o in orders]
        return
    symbol = (draft.get("spread") or {}).get("underlying_symbol")
    symbol = symbol or next((p.symbol for c in sorted(held) for p in positions[c]), None)
    scope.occupied_spreads[plan_id] = {"plan_id": plan_id, "symbol": symbol or str(draft.get("conid")), "reason": reason}


def _record_option(scope, plan_id, draft, fills, orders, bound_account):
    conid = draft["conid"]
    scope.option_contracts.add(conid)
    if any(f.get("account") != scope.account or f.get("conid") != conid
           or f.get("side") not in {"BOT", "SLD"} for f in fills):
        scope.blocked_plans.setdefault(plan_id, _SHARED_OPTION)
        scope.blocked_contracts.setdefault(conid, _SHARED_OPTION)
        return
    net_qty = sum(number(f["quantity"]) * (1 if f["side"] == "BOT" else -1) for f in fills)
    if net_qty or orders:
        scope.option_owners.setdefault(conid, set()).add(plan_id)
    if not bound_account:
        return
    if net_qty and (net_qty <= 0 or scope.signed_positions.get(conid) != net_qty
                    or conid not in scope.verified_position_accounts):
        scope.blocked_plans[plan_id] = "The option's signed broker quantity does not match its registered fills."
        scope.blocked_contracts.setdefault(conid, _SHARED_OPTION)
    scope.option_quantities[plan_id] = net_qty
    if any(getattr(o, "conid", None) != conid or getattr(o, "account", scope.account) not in {None, scope.account}
           for o in orders):
        scope.blocked_contracts.setdefault(conid, _SHARED_OPTION)


def _record_plan(scope, plan, rows, fills_by_ref, orders_by_ref, positions, account_hash, now):
    plan_id, draft = plan["id"], plan["draft"]
    packages = [json.loads(row["payload"]) for row in rows]
    fills = [fill for row in rows for fill in fills_by_ref[row["order_ref"]]]
    orders = [order for row in rows for order in orders_by_ref[row["order_ref"]]]
    scope.plan_working_orders[plan_id] = [order.order_id for order in orders]
    bound_account = bool(rows and account_hash and all(row["account_hash"] == account_hash for row in rows))
    if rows and draft.get("instrument") in {"option", "option_spread"}:
        _record_position_evidence(scope, plan_id, draft, rows, packages, fills, orders, positions, now)
    if draft.get("instrument") == "option_spread" and not rows:
        scope.spread_plans.add(plan_id)
        scope.blocked_plans[plan_id] = _SPREAD_EXIT
    elif draft.get("instrument") == "option_spread" or any(
        p.get("sec_type") == "BAG" or p.get("combo_conids") for p in packages
    ):
        _record_spread(scope, plan_id, draft, rows, packages, fills, orders, positions, bound_account)
    elif rows:
        if not bound_account:
            scope.blocked_plans[plan_id] = _OTHER_ACCOUNT
        if draft.get("instrument") == "option":
            _record_option(scope, plan_id, draft, fills, orders, bound_account)


def _record_position_evidence(scope, plan_id, draft, rows, packages, fills, orders, positions, now):
    parsed = PlanDraft.model_validate(draft)
    contracts = [parsed.conid, parsed.spread.short_conid] if parsed.spread else [parsed.conid]
    bindings = {row["order_ref"]: {"account_hash": row["account_hash"], "leg": package}
                for row, package in zip(rows, packages)}
    scope.position_evidence[plan_id] = OptionEvidence(
        draft=parsed, now=now, account=scope.account, orders=bindings, fills=fills,
        holdings=[p for conid in contracts for p in positions.get(conid, ())],
        has_working_entry=any(is_entry_role(bindings[order.order_ref]["leg"]["role"]) for order in orders),
    )


def _record_external_orders(scope, open_orders, refs):
    for order in open_orders:
        if order.order_ref in refs:
            continue
        conid = getattr(order, "conid", None)
        if conid is None or conid in _COMBO_CONIDS or getattr(order, "sec_type", None) == "BAG":
            scope.option_scope_reason = _UNKNOWN_COMBO
            if conid is not None:
                scope.blocked_contracts[conid] = _UNKNOWN_COMBO
        elif conid in scope.option_contracts:
            scope.blocked_contracts.setdefault(conid, _SHARED_OPTION)
        if conid is not None:
            scope.external_working_orders.setdefault(conid, []).append(order.order_id)
    for conid, plans in scope.option_owners.items():
        if len(plans) > 1:
            scope.blocked_contracts.setdefault(conid, _SHARED_OPTION)


def _record_external_fills(scope, fills, refs):
    groups = defaultdict(list)
    for fill in fills:
        if fill.get("account") != scope.account or fill.get("order_ref") in refs:
            continue
        if fill.get("sec_type") not in _OPTION_TYPES:
            continue
        identity = fill.get("perm_id") or fill.get("order_ref") or fill.get("execution_id")
        groups[identity].append(fill)
    unresolved = False
    for group in groups.values():
        conids = {f["conid"] for f in group if f["sec_type"] != "BAG" and (f.get("conid") or 0) > 0}
        combo = any(f["sec_type"] == "BAG" for f in group) or len(conids) > 1
        if combo:
            unresolved |= len(conids) < 2
            for conid in conids & scope.signed_positions.keys():
                scope.blocked_contracts.setdefault(conid, _UNKNOWN_COMBO)
    unbound = scope.option_contracts & (scope.signed_positions.keys() - scope.option_owners.keys())
    if unresolved or any(scope.signed_positions[conid] < 0 and conid not in scope.blocked_contracts for conid in unbound):
        for conid in unbound:
            scope.blocked_contracts.setdefault(conid, _UNKNOWN_COMBO)


async def load_exit_scope(engine: "PlanEngine") -> OptionExitScope:
    account = _account(engine.adapter) if engine._adapter_connected() else None
    scope = OptionExitScope(account)
    write_seq = getattr(engine.db, "_write_seq", None)
    plans = await engine.db.engine_plans()
    refs = {row["order_ref"]: row for row in await engine.db.engine_order_refs() if row["submitted"]}
    fills = await engine.db.broker_executions()
    broker = engine.adapter.get_reconciliation() if account else None
    if account and _account(engine.adapter) != account:
        scope.account = account = None
        broker = None
    scope.reconciliation = broker
    positions = _record_positions(scope, broker.positions if broker else [])
    open_orders = broker.open_orders if broker else []
    rows_by_plan, fills_by_ref, orders_by_ref = (defaultdict(list) for _ in range(3))
    for row in refs.values():
        rows_by_plan[row["plan_id"]].append(row)
    for fill in fills:
        fills_by_ref[fill.get("order_ref")].append(fill)
    for order in open_orders:
        orders_by_ref[order.order_ref].append(order)
    account_hash = sha256(account.encode()).hexdigest() if account else None
    now = engine.now()
    for plan in plans:
        _record_plan(scope, plan, rows_by_plan[plan["id"]], fills_by_ref, orders_by_ref, positions, account_hash, now)
    _record_external_orders(scope, open_orders, refs)
    _record_external_fills(scope, fills, refs)
    if write_seq != getattr(engine.db, "_write_seq", None):
        scope.option_scope_reason = "Broker records changed while checking option ownership. Refresh Live and try again."
        scope.unfilled_spreads.clear()
    for plan_id, evidence in scope.position_evidence.items():
        evidence.ownership_reason = _position_ownership(scope, plan_id, evidence)
    return scope


async def _option_instrument(adapter, conid, *, with_quote):
    try:
        metadata = await adapter.contract_metadata(conid)
    except (IBKRError, KeyError, ValueError, RuntimeError, TimeoutError):
        return {}, None
    if not with_quote:
        return metadata, None
    try:
        quote = await adapter.get_quote(conid, contract_info=metadata)
    except (IBKRError, KeyError, ValueError, RuntimeError, TimeoutError):
        quote = None
    return metadata, quote


def _evidence_conids(evidence):
    draft = evidence.draft
    ids = {draft.conid}
    if draft.spread:
        ids.add(draft.spread.short_conid)
    saved = draft.option_anchor or draft.spread
    if saved:
        ids.add(saved.underlying_conid)
    return ids


def _position_read_conids(evidence):
    if evidence.has_working_entry or evidence.holdings:
        return _evidence_conids(evidence)
    fills = reconcile_option_fills(evidence)
    if evidence.fills and (fills.reason or fills.bought > fills.sold):
        return _evidence_conids(evidence)
    return set()


def _position_ownership(scope, plan_id, evidence):
    for conid in _evidence_conids(evidence):
        owners = scope.spread_owners.get(conid, set()) | scope.option_owners.get(conid, set())
        if len(owners) > 1 or any(owner != plan_id for owner in owners):
            return _SHARED_OPTION
        if scope.blocked_contracts.get(conid) == _UNKNOWN_COMBO:
            return _UNKNOWN_COMBO
    return scope.option_scope_reason


def managed_exit_evidence(scope: OptionExitScope, plan_id: str) -> OptionEvidence:
    evidence = scope.position_evidence.get(plan_id)
    if not evidence or not scope.account:
        raise PlanConflict("Verify the paper account and submitted option position before previewing an exit.")
    if evidence.ownership_reason:
        raise PlanConflict(evidence.ownership_reason)
    ids = {evidence.draft.conid}
    if evidence.draft.spread:
        ids.add(evidence.draft.spread.short_conid)
    if any(order.order_ref in evidence.orders or getattr(order, "conid", None) in ids
           for order in getattr(scope.reconciliation, "open_orders", [])):
        raise PlanConflict("A working order overlaps this position. Reconcile it at IBKR first.")
    for ref, order in evidence.orders.items():
        leg = order["leg"]
        if leg["role"] in {"exit", "trim"} and reconciled_exit_units(evidence, ref) != number(leg["quantity"]):
            raise PlanConflict("An earlier exit has unresolved broker evidence. Check IBKR first.")
    return evidence


async def read_option_positions(engine: "PlanEngine", *, scope: OptionExitScope | None = None) -> dict[str, OptionPosition]:
    if scope is None:
        scope = await load_exit_scope(engine)
    inputs = scope.position_evidence
    if not inputs:
        return {}
    quote_ids = set().union(*(_position_read_conids(evidence) for evidence in inputs.values()))
    identities = quote_ids | {e.draft.conid for e in inputs.values() if e.fills}
    identities |= {e.draft.spread.short_conid for e in inputs.values() if e.fills and e.draft.spread}
    conids = sorted(identities)
    instruments = {}
    if scope.account:
        results = await asyncio.gather(*(_option_instrument(engine.adapter, cid, with_quote=cid in quote_ids) for cid in conids))
        instruments = dict(zip(conids, results))
        if _account(engine.adapter) != scope.account:
            scope.account = None
            scope.reconciliation = None
            scope.unfilled_spreads.clear()
            instruments.clear()
    positions = {}
    now = engine.now()
    for plan_id, evidence in inputs.items():
        evidence.account = scope.account
        evidence.now = now
        evidence.ownership_reason = _position_ownership(scope, plan_id, evidence)
        for conid in _evidence_conids(evidence):
            metadata, quote = instruments.get(conid, ({}, None))
            if metadata:
                evidence.contracts[conid] = metadata
            if quote:
                evidence.quotes[conid] = quote
        positions[plan_id] = reconcile_option(evidence)
    return positions
