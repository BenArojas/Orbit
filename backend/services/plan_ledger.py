"""Engine ledger: join registered order refs to broker executions and derive risk state."""
import hashlib
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from domain.option_positions import reconcile_option_fills
from models.live_options import OptionEvidence
from models.plan_engine import PlanDraft
from services.plan_values import ET, number


def fill_match_failure(fill, ref):
    if not ref:
        return "unknown_order_reference"
    payload = json.loads(ref["payload"])
    if payload.get("sec_type") == "BAG":
        allowed = set(payload.get("combo_conids") or [payload["conid"]])
        if fill.get("sec_type") != "BAG" and fill.get("conid") not in allowed:
            return "contract_mismatch"
    elif fill.get("conid") != payload["conid"]:
        return "contract_mismatch"
    if hashlib.sha256(str(fill.get("account", "")).encode()).hexdigest() != ref["account_hash"]:
        return "account_mismatch"
    return None


def _match_fills(fills, refs, today):
    grouped, unmatched, inconsistent = {}, 0, False
    for fill in fills:
        ref = refs.get(fill.get("order_ref"))
        if fill_match_failure(fill, ref):
            if ref:
                inconsistent = True
            unmatched += 1
            try:
                timestamp = datetime.fromisoformat(fill["executed_at"])
                if timestamp.tzinfo is None or timestamp.astimezone(ET).date() >= today:
                    inconsistent = True
            except (KeyError, ValueError, TypeError):
                inconsistent = True
            continue
        grouped.setdefault(ref["plan_id"], []).append(fill)
    return grouped, unmatched, inconsistent


def _apply_fill_cash(fill, is_bag_short_leg, quantity, price, multiplier, when, is_short, acc):
    if is_bag_short_leg:
        acc["cash"] += quantity * price * multiplier
    elif fill["side"] == "BOT":
        acc["bought"] += quantity
        acc["cash"] -= quantity * price * multiplier
        if is_short:
            acc["last"] = when
    else:
        acc["sold"] += quantity
        acc["cash"] += quantity * price * multiplier
        if not is_short:
            acc["last"] = when


def _apply_fill(fill, refs, filled_by_ref, multiplier, policies, now_fn, acc, *, is_short=False):
    try:
        quantity, price = number(fill["quantity"]), number(fill["price"])
        when = datetime.fromisoformat(fill["executed_at"])
        if when.tzinfo is None or when > now_fn() + timedelta(seconds=5) or quantity <= 0 or quantity % 1 or price <= 0 or fill["side"] not in {"BOT", "SLD"} or fill.get("currency") != "USD":
            raise ValueError("Invalid execution")
        leg = json.loads(refs[fill["order_ref"]]["payload"])
        is_bag = leg.get("sec_type") == "BAG"
        short_conid = (leg.get("combo_conids") or [None, None])[1] if is_bag else None
        is_bag_short_leg = is_bag and fill.get("sec_type") != "BAG" and fill.get("conid") == short_conid
        if not is_bag_short_leg:
            total = filled_by_ref.get(fill["order_ref"], Decimal(0)) + quantity
            filled_by_ref[fill["order_ref"]] = total
            if total > leg["quantity"] or fill["side"] != ("BOT" if leg["action"] == "BUY" else "SLD"):
                raise ValueError("Execution does not match registered order")
        elif fill["side"] != "SLD":
            raise ValueError("Short combo leg execution must be SLD")
        _apply_fill_cash(fill, is_bag_short_leg, quantity, price, multiplier, when, is_short, acc)
        commission = fill.get("commission")
        if not commission or commission.get("currency") != "USD":
            acc["unknown"] = True
        else:
            acc["fees"] += number(commission["amount"])
        if "_stop" in fill["order_ref"] and fill["side"] in {"SLD", "BOT"}:
            deadline = when + timedelta(minutes=policies.cooldown_minutes)
            acc["cooldown"] = max(acc["cooldown"], deadline) if acc["cooldown"] else deadline
            acc["last"] = when
        acc["executions"].append({k: fill[k] for k in ("execution_id", "order_ref", "executed_at", "quantity", "price", "side")})
    except (ValueError, KeyError, TypeError):
        acc["unknown"] = True


def _plan_fill_state(plan_id, fills, refs, draft, policies, now_fn, today):
    if any(json.loads(refs[fill["order_ref"]]["payload"]).get("role") == "option_exit" for fill in fills):
        return _managed_option_fill_state(plan_id, fills, refs, draft, now_fn(), today)
    multiplier = 100 if draft.instrument in ("option", "option_spread") else 1
    filled_by_ref = {}
    acc = {"bought": Decimal(0), "sold": Decimal(0), "cash": Decimal(0), "fees": Decimal(0),
           "unknown": False, "executions": [], "last": None, "cooldown": None}
    bag_refs_with_summary = {
        f.get("order_ref") for f in fills if f.get("sec_type") == "BAG" and f.get("order_ref")
    }
    is_short = draft.direction == "short"
    for fill in sorted(fills, key=lambda f: (f.get("executed_at") or "", f["execution_id"])):
        if fill.get("order_ref") in bag_refs_with_summary and fill.get("sec_type") != "BAG":
            continue
        _apply_fill(fill, refs, filled_by_ref, multiplier, policies, now_fn, acc, is_short=is_short)
    bought, sold, cash, fees = acc["bought"], acc["sold"], acc["cash"], acc["fees"]
    unknown, last = acc["unknown"], acc["last"]
    is_short = draft.direction == "short"
    entered, exited = (sold, bought) if is_short else (bought, sold)
    if exited > entered:
        unknown = True
    closed = entered > 0 and entered == exited
    net = cash - fees if closed and not unknown else None
    loss, incomplete = Decimal(0), False
    if closed and last and last.astimezone(ET).date() == today:
        if net is None:
            incomplete = True
        else:
            loss = max(Decimal(0), -net)
    if unknown:
        incomplete = True
    state = {"plan_id": plan_id, "bought": str(bought), "sold": str(sold),
             "open_quantity": str(entered - exited), "status": "unresolved" if unknown else "closed" if closed else "open",
             "net_realized": str(net) if net is not None else None,
             "closed_at": last.isoformat() if closed and last else None, "executions": acc["executions"]}
    return state, acc["cooldown"], loss, incomplete


def _managed_option_fill_state(plan_id, fills, refs, draft, now, today):
    matched = {fill["order_ref"]: refs[fill["order_ref"]] for fill in fills}
    orders = {ref: {"account_hash": row["account_hash"], "leg": json.loads(row["payload"])}
              for ref, row in matched.items()}
    executions, latest = [], None
    for fill in fills:
        try:
            timestamp = datetime.fromisoformat(fill["executed_at"])
            if timestamp.tzinfo is None or timestamp > now + timedelta(seconds=5) or fill.get("currency") != "USD":
                raise ValueError("Invalid execution")
            latest = max(latest, timestamp) if latest else timestamp
            executions.append({key: fill[key] for key in ("execution_id", "order_ref", "executed_at", "quantity", "price", "side")})
        except (KeyError, ValueError, TypeError):
            return _unresolved_option_state(plan_id)
    evidence = OptionEvidence(draft=draft, now=now, account=fills[0].get("account"), orders=orders, fills=fills, holdings=[])
    confirmed = reconcile_option_fills(evidence)
    if confirmed.reason:
        return _unresolved_option_state(plan_id)
    closed = confirmed.bought > 0 and confirmed.bought == confirmed.sold
    net = ((confirmed.proceeds - confirmed.debit) * 100 - confirmed.fees
           if closed and confirmed.fees is not None else None)
    loss = max(Decimal(0), -net) if net is not None and latest.astimezone(ET).date() == today else Decimal(0)
    state = {"plan_id": plan_id, "bought": str(confirmed.bought), "sold": str(confirmed.sold),
             "open_quantity": str(confirmed.bought - confirmed.sold), "status": "closed" if closed else "open",
             "net_realized": str(net) if net is not None else None, "closed_at": latest.isoformat() if closed else None,
             "executions": executions}
    return state, None, loss, confirmed.fees is None


def _unresolved_option_state(plan_id):
    return ({"plan_id": plan_id, "bought": "0", "sold": "0", "open_quantity": "0", "status": "unresolved",
             "net_realized": None, "closed_at": None, "executions": []}, None, Decimal(0), True)


async def reconcile_ledger(engine):
    await engine.adapter.flush_storage()
    policies = await engine.settings()
    plans = {p["id"]: p for p in await engine.db.engine_plans()}
    refs = {r["order_ref"]: r for r in await engine.db.engine_order_refs()}
    today = engine.now().astimezone(ET).date()
    grouped, unmatched, inconsistent = _match_fills(await engine.db.broker_executions(), refs, today)
    states, cooldown = [], None
    loss, incomplete = Decimal(0), inconsistent
    for plan_id, fills in grouped.items():
        draft = PlanDraft.model_validate(plans[plan_id]["draft"])
        state, plan_cooldown, plan_loss, plan_incomplete = _plan_fill_state(
            plan_id, fills, refs, draft, policies, engine.now, today,
        )
        if plan_cooldown is not None:
            cooldown = max(cooldown, plan_cooldown) if cooldown else plan_cooldown
        loss += plan_loss
        incomplete = incomplete or plan_incomplete
        states.append(state)
    open_refs = [o.order_ref for o in getattr(engine.adapter.get_reconciliation(), "open_orders", []) if o.order_ref in refs]
    await engine.db.record_engine_reconciliation(states, cooldown.astimezone(timezone.utc).isoformat() if cooldown else None, open_refs)
    return {"trades": states, "unmatched_execution_count": unmatched, "realized_loss_today": str(loss),
            "incomplete": incomplete, "cooldown_until": await engine.db.engine_cooldown()}
