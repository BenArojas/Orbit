"""Read-only memory projection of the durable engine store."""
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal

from models.agent_runtime import MemoryStat
from models.plan_engine import GuardSettings, PlanDraft
from services.plan_ledger import _match_fills, _plan_fill_state
from services.plan_values import ET


async def memory_preview(db, level):
    if level == 0:
        return None
    now = datetime.now(timezone.utc)
    today = now.astimezone(ET).date()
    plans = {p["id"]: p for p in await db.engine_plans()}
    refs = {r["order_ref"]: r for r in await db.engine_order_refs()}
    grouped, _, _ = _match_fills(await db.broker_executions(), refs, today)
    results = defaultdict(list)
    for plan_id, fills in grouped.items():
        revisions = await db.engine_revisions(plan_id)
        draft = _traded_draft(revisions, plans[plan_id], refs, fills)
        state, *_ = _plan_fill_state(plan_id, fills, refs, draft, GuardSettings(), lambda: now, today)
        if state["status"] == "closed" and state["net_realized"] is not None:
            basis = _planned_risk(draft, refs, fills)
            if basis > 0:
                results[draft.playbook or "unclassified"].append(Decimal(state["net_realized"]) / basis)
    return [_stats(playbook, values) for playbook, values in sorted(results.items())]


def _traded_draft(revisions, current, refs, fills):
    entry = next((refs[f["order_ref"]] for f in fills if f.get("side") == "BOT"), None)
    revision = next((p for p in revisions if entry and p["revision"] == entry["revision"]), current)
    return PlanDraft.model_validate(revision["draft"])


def _planned_risk(draft, refs, fills):
    import json

    entry = next((refs[f["order_ref"]] for f in fills if f.get("side") == "BOT"), None)
    if not entry:
        return Decimal(0)
    unit = draft.entry * 100 if draft.instrument == "option" else draft.entry - draft.stop
    return unit * json.loads(entry["payload"])["quantity"]


def _stats(playbook, values):
    wins = sum(v > 0 for v in values)
    return MemoryStat(playbook=playbook, trades=len(values), wins=wins,
                      win_rate=f"{Decimal(wins) / len(values):.4f}",
                      average_r=f"{sum(values) / len(values):.4f}")
