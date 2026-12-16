import hashlib
import json
from datetime import date, datetime, time, timedelta, timezone

from pydantic import ValidationError

from domain.agent_review import ScenarioBranch, evaluate_review, evaluate_scenario, finding
from models.agent_review import PlanSelection, ReviewSnapshot, ScenarioSelection
from models.plan_engine import PlanDraft
from models.scenarios import ScenarioBranchCreate
from services.plan_preflight import verify_engine_contract
from services.plan_values import ET, number
from services.review import connected_review_account
from services.scenario_trees import _scenario_quote, _validate_branch, _validate_identity


def _fingerprint(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


def _warm_quote(adapter, conid, now):
    pool = getattr(adapter, "_quote_pool", None)
    if pool is None or not adapter.is_connected():
        return None, None, None, None
    quote = pool.get_warm(conid)
    source, price, deadline = _scenario_quote(quote, now)
    return source, price, getattr(quote, "received_at", None) if price is not None else None, deadline


def _contract_tick(draft, meta, short_meta):
    if not meta:
        return None
    try:
        verify_engine_contract(meta, draft, short_metadata=short_meta)
        if draft.spread and str(meta.get("symbol", "")).upper() != draft.spread.underlying_symbol.upper():
            return None
        return number("0.01" if draft.spread else meta.get("min_tick"))
    except ValueError:
        return None


def _earnings(catalyst, now):
    day = now.astimezone(ET).date()
    if not catalyst or catalyst.get("fetched_date") != day.isoformat() or catalyst.get("earnings_status") == "unavailable":
        return None, None
    try:
        earnings_date = date.fromisoformat(str(catalyst.get("earnings_date"))[:10])
    except ValueError:
        return None, None
    return (earnings_date - day).days, datetime.combine(day + timedelta(days=1), time.min, tzinfo=ET)


def _deadline(now, *limits):
    return min((limit for limit in limits if limit is not None and limit > now), default=None)


def _status(status, label, detail, *, link=False):
    code = "scenario_link_invalid" if link else "review_target_unavailable"
    return ReviewSnapshot(status=status, label=label, findings=[
        finding(code, label, detail, "Select the current saved revision and review again.", severity="warning"),
    ])


async def _resolve_plan(selection, *, db, adapter, scope, now):
    record = await db.engine_plan(selection.plan_id)
    if record is None:
        return _status("unavailable", "Saved plan unavailable", "The selected saved plan could not be loaded.")
    bindings = await db.engine_plan_review_bindings([selection.plan_id])
    if any(account != scope[1] for account in bindings.values()):
        return _status("unavailable", "Saved plan unavailable", "This plan is bound to a different broker account or the account is disconnected.")
    if record["revision"] != selection.revision:
        return _status("changed", "Saved plan changed", "The saved plan revision changed.")
    try:
        draft = PlanDraft.model_validate(record["draft"])
    except ValidationError:
        return _status("insufficient", "Saved plan incomplete", "The saved plan has invalid prices or structure.")
    meta = await db.get_cached_contract_metadata(draft.conid)
    short_meta = await db.get_cached_contract_metadata(draft.spread.short_conid) if draft.spread else None
    tick = _contract_tick(draft, meta, short_meta)
    underlying = draft.spread or draft.option_anchor
    conid = underlying.underlying_conid if underlying else draft.conid if draft.instrument == "stock" else None
    catalyst = await db.get_cached_catalyst(conid) if conid is not None else None
    days, earnings_deadline = _earnings(catalyst, now)
    quote_conid = conid or draft.conid
    source, price, observed, quote_deadline = _warm_quote(adapter, quote_conid, now)
    quote_label = "underlying" if underlying else "stock" if draft.instrument == "stock" else "option premium"
    findings = evaluate_review(draft, tick=tick, price=price, now=now, earnings_days=days, quote_label=quote_label, quote_source=source)
    symbol = (meta or {}).get("symbol") or (underlying.underlying_symbol if underlying else None)
    expired = draft.entry_expires_at is not None and draft.entry_expires_at <= now
    return ReviewSnapshot(status="ready", label=f"{symbol} saved plan" if symbol else "Saved plan", findings=list(findings),
                          observed_at=observed, valid_until=_deadline(now, quote_deadline, earnings_deadline, draft.entry_expires_at),
                          fingerprint=_fingerprint(scope, record, bindings, symbol, tick, days, expired, [(item.code, item.facts) for item in findings]))


def _linked_nodes(tree):
    nodes = tree["nodes"]
    by_id = {node["id"]: node for node in nodes}
    roots = [node for node in nodes if node.get("parent_node_id") is None]
    if len(by_id) != len(nodes) or len(roots) != 1 or roots[0]["plan_id"] != tree["root_plan_id"]:
        raise ValueError("The scenario needs one valid primary plan link.")
    for node in nodes:
        visited = {node["id"]}
        current = node
        while (parent := current.get("parent_node_id")) is not None:
            if parent in visited or parent not in by_id:
                raise ValueError("A scenario parent link is missing or circular.")
            visited.add(parent)
            current = by_id[parent]
    return nodes


def _branch(node, draft, tree):
    kind = node["branch_kind"]
    parent_id = node.get("parent_node_id")
    condition, threshold = node.get("trigger_condition"), node.get("trigger_price")
    _validate_identity(draft, tree["underlying_conid"], tree["underlying_symbol"])
    if kind == "primary":
        if parent_id is not None or condition is not None or threshold is not None:
            raise ValueError("The primary scenario path has invalid branch fields.")
    else:
        if parent_id is None:
            raise ValueError("A scenario alternative needs a parent path.")
        _validate_branch(ScenarioBranchCreate(plan_id=node["plan_id"], label=node["label"], branch_kind=kind,
                                              trigger_price=threshold, trigger_condition=condition))
    return ScenarioBranch(node["id"], kind, parent_id, condition, threshold, draft)


async def _scenario_branches(nodes, tree, revisions, db):
    branches = []
    for node in nodes:
        plan = await db.engine_plan(node["plan_id"])
        if plan is None:
            return _status("insufficient", "Scenario link unavailable", "A linked saved plan is missing.", link=True)
        if plan["revision"] != revisions[node["plan_id"]]:
            return _status("changed", "Scenario changed", "A linked saved plan revision changed.", link=True)
        branches.append(_branch(node, PlanDraft.model_validate(plan["draft"]), tree))
    return tuple(branches)


async def _resolve_scenario(selection, *, db, adapter, scope, now):
    tree = await db.scenario_tree(selection.scenario_tree_id)
    if tree is None:
        return _status("unavailable", "Scenario unavailable", "The selected saved scenario could not be loaded.", link=True)
    if tree["updated_at"] != selection.updated_at:
        return _status("changed", "Scenario changed", "The saved scenario was updated.", link=True)
    try:
        nodes = _linked_nodes(tree)
        ids = [node["plan_id"] for node in nodes]
        if len(ids) != len(set(ids)):
            raise ValueError("A plan is linked more than once.")
        bindings = await db.engine_plan_review_bindings(ids)
        if any(account != scope[1] for account in bindings.values()):
            return _status("unavailable", "Scenario unavailable", "A linked plan is bound to a different broker account or the account is disconnected.", link=True)
        if selection.revisions.keys() != set(ids):
            return _status("changed", "Scenario links changed", "The selection must include every linked saved plan revision.", link=True)
        branches = await _scenario_branches(nodes, tree, selection.revisions, db)
    except (KeyError, ValueError):
        return _status("insufficient", "Scenario link invalid", "The tree has an invalid parent, condition, or linked underlying.", link=True)
    if isinstance(branches, ReviewSnapshot):
        return branches
    source, price, observed, quote_deadline = _warm_quote(adapter, tree["underlying_conid"], now)
    findings = evaluate_scenario(branches, price=price, now=now)
    if price is None:
        findings += (finding("quote_unknown", "Underlying quote unavailable",
                             "The current path conditions require a fresh cached underlying quote.",
                             "Review again after the underlying quote refreshes."),)
    expires = [branch.draft.entry_expires_at for branch in branches]
    expired = [expiry is not None and expiry <= now for expiry in expires]
    return ReviewSnapshot(status="ready" if price is not None else "insufficient", label=f"{tree['underlying_symbol']} scenario", findings=list(findings),
                          observed_at=observed, valid_until=_deadline(now, quote_deadline, *expires),
                          fingerprint=_fingerprint(scope, tree, selection.revisions, bindings, source, expired, [(item.code, item.facts) for item in findings]))


async def resolve_plan_review(
    selection: PlanSelection | ScenarioSelection, *, db, adapter, now: datetime | None = None,
) -> ReviewSnapshot:
    scope = connected_review_account(adapter)
    current = now or datetime.now(timezone.utc)
    if isinstance(selection, PlanSelection):
        return await _resolve_plan(selection, db=db, adapter=adapter, scope=scope, now=current)
    return await _resolve_scenario(selection, db=db, adapter=adapter, scope=scope, now=current)
