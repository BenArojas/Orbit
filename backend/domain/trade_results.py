"""Shared Review and agent-memory accounting over durable broker records."""
import json
from collections import defaultdict
from decimal import Decimal

from domain.review_analytics import (
    classify_discipline,
    compute_excursion,
    compute_execution_quality,
    time_of_day_bucket,
)
from domain.trade_story import trade_timeline, utc
from models.agent_runtime import MemoryStat
from models.plan_engine import GuardSettings, PlanDraft
from services.plan_ledger import _plan_fill_state, fill_match_failure
from services.plan_values import ET


def classify_fills(records):
    refs = {row["order_ref"]: row for row in records["refs"]}
    broker_legs = {}
    for event in records["events"]:
        if event["kind"] == "submission":
            for leg in event["payload"].get("broker_legs", []):
                broker_legs[leg["order_ref"]] = leg
    matched, unmatched = defaultdict(list), []
    for fill in records["fills"]:
        key = fill.get("order_ref")
        ref = refs.get(key)
        reason = fill_match_failure(fill, ref)
        if not reason and broker_id_conflict(fill, broker_legs.get(key, {})):
            reason = "broker_order_mismatch"
        if reason:
            unmatched.append({**fill, "reason": reason})
        else:
            matched[ref["plan_id"]].append(fill)
    return refs, matched, unmatched


def broker_id_conflict(fill, leg):
    return any(fill.get(key) and leg.get(key) and fill[key] != leg[key] for key in ("order_id", "perm_id"))


def _entry_ref(ordered, refs, direction):
    entry_side = "SLD" if direction == "short" else "BOT"
    return next((refs[fill["order_ref"]] for fill in ordered if fill["side"] == entry_side), None)


def _default_journal(journal):
    if not journal:
        return {"tags": [], "notes": "", "market_posture": None, "updated_at": None}
    return journal


def trade_result(plan, revisions, refs, fills, now, *, events=None, daily_bars=None, journal=None):
    ordered = sorted(fills, key=lambda f: (f.get("executed_at") or "", f["execution_id"]))
    base_draft = PlanDraft.model_validate(plan["draft"])
    entry = _entry_ref(ordered, refs, base_draft.direction)
    revision = revisions.get(entry["revision"]) if entry else None
    draft = PlanDraft.model_validate((revision or plan)["draft"])
    basis = planned_risk(draft, refs, entry) if revision else None
    state, *_ = _plan_fill_state(plan["id"], ordered, refs, draft, GuardSettings(), lambda: now, now.astimezone(ET).date())
    net = state["net_realized"]
    if not revision:
        state["status"], net = "unresolved", None
    eq, avg_entry, qty_sum, opened_at = compute_execution_quality(draft, ordered, basis)
    excursion = compute_excursion(
        draft, avg_entry, qty_sum, opened_at, state["closed_at"], basis, daily_bars or [], ordered,
    )
    return {
        "plan_id": plan["id"], "conid": draft.conid, "instrument": draft.instrument,
        "direction": draft.direction,
        "symbol": next((fill["symbol"] for fill in ordered if fill.get("symbol")), None),
        "playbook": draft.playbook or "unclassified", "traded_revision": revision["revision"] if revision else None,
        "status": state["status"], "opened_at": utc(opened_at), "closed_at": state["closed_at"],
        "net_realized_usd": net, "planned_risk_usd": str(basis) if basis is not None else None,
        "realized_r": str(Decimal(net) / basis) if net is not None and basis else None,
        "execution_quality": eq, "excursion": excursion,
        "discipline": classify_discipline(state["status"], events or [], ordered, refs, draft.direction),
        "time_of_day": time_of_day_bucket(opened_at),
        "journal": _default_journal(journal),
    }


def planned_risk(draft, refs, entry):
    entry_action = "SELL" if draft.direction == "short" else "BUY"
    quantity = sum(leg["quantity"] for ref in refs.values()
                   if ref["plan_id"] == entry["plan_id"] and ref["revision"] == entry["revision"]
                   and (leg := json.loads(ref["payload"]))["action"] == entry_action)
    if draft.instrument in ("option", "option_spread"):
        unit = draft.entry * 100
    else:
        unit = abs(draft.entry - draft.stop)
    return quantity * unit if quantity > 0 and unit > 0 else None


def playbook_stats(trades):
    groups = defaultdict(list)
    for trade in trades:
        if trade["realized_r"] is not None:
            groups[trade["playbook"]].append(Decimal(trade["realized_r"]))
    return [memory_stat(playbook, values) for playbook, values in sorted(groups.items())]


def memory_stat(playbook, values):
    wins = sum(value > 0 for value in values)
    return MemoryStat(playbook=playbook, trades=len(values), wins=wins,
                      win_rate=f"{Decimal(wins) / len(values):.4f}", average_r=f"{sum(values) / len(values):.4f}")


def project_trades(records, now, *, stories=False):
    refs, matched, unmatched = classify_fills(records)
    revisions, events, orders = defaultdict(dict), defaultdict(list), defaultdict(list)
    for row in records["revisions"]:
        revisions[row["id"]][row["revision"]] = row
    for row in records["events"]:
        events[row["plan_id"]].append(row)
    for ref in refs.values():
        orders[ref["plan_id"]].append(ref)
    journals = records.get("journals") or {}
    bars_by_conid = records.get("daily_bars") or {}
    trades = []
    for plan in records["plans"]:
        pid = plan["id"]
        if pid not in matched:
            continue
        conid = int(plan["draft"]["conid"])
        trade = trade_result(
            plan, revisions[pid], refs, matched[pid], now,
            events=events[pid], daily_bars=bars_by_conid.get(conid, []), journal=journals.get(pid),
        )
        if stories:
            trade["timeline"] = trade_timeline(revisions[pid], orders[pid], events[pid], matched[pid])
        trades.append(trade)
    trades.sort(key=lambda trade: (trade["closed_at"] or "", trade["plan_id"]), reverse=True)
    return trades, unmatched_activity(unmatched, records["unmatched"]) if stories else []


def unmatched_activity(fills, positions):
    items = [
        {**fill, "kind": "execution", "id": fill["execution_id"], "at": utc(fill.get("executed_at")),
         "quantity": str(fill["quantity"]), "price": str(fill["price"])}
        for fill in fills
    ] + [
        {**{k: v for k, v in row["payload"].items() if k != "account_hash"}, "id": f"position:{row['id']}"}
        for row in positions
    ]
    return sorted(items, key=lambda row: (row.get("at") or row.get("observed_to") or "", row["id"]), reverse=True)
