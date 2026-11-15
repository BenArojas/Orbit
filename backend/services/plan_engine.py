"""Deterministic plans, sizing, packages, and paper preflight; never sends orders."""
import json
import hashlib
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

import exchange_calendars as xcals

from models.plan_engine import GuardSettings, PlanDraft
from services.market_data_quality import quote_quality
from services.plan_store import PlanConflict

ET = ZoneInfo("America/New_York")


def number(value):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("Missing or invalid decimal value") from None
    if not result.is_finite():
        raise ValueError("Non-finite decimal value")
    return result


def sizing(draft: PlanDraft, tick: Decimal):
    if tick <= 0:
        raise ValueError("Missing broker tick size")
    prices = [draft.entry, *draft.targets, *([draft.stop] if draft.stop else []), *([draft.trigger] if draft.trigger else [])]
    if any(price % tick for price in prices):
        raise ValueError("Prices must align to the broker tick size")
    unit_risk = draft.entry * 100 if draft.instrument == "option" else draft.entry - draft.stop
    quantity = int(draft.risk_budget // unit_risk)
    return {"quantity": quantity, "unit_risk": str(unit_risk), "planned_risk": str(unit_risk * quantity),
            "notional": str(draft.entry * quantity * (100 if draft.instrument == "option" else 1)),
            "risk_description": "Full premium before fees" if draft.instrument == "option" else "Price-to-stop risk; gaps, slippage and fees may increase the loss"}


def session_bounds(now):
    if now.tzinfo is None:
        raise ValueError("An aware UTC clock is required")
    calendar = xcals.get_calendar("XNYS")
    day = now.astimezone(ET).date()
    if not calendar.is_session(day):
        return None
    return (calendar.session_open(day).to_pydatetime(), calendar.session_close(day).to_pydatetime())


def package(plan, size, *, now):
    draft = PlanDraft.model_validate(plan["draft"])
    base = f"ORBIT:P2:{plan['id']}:{plan['revision']}"
    quantity = size["quantity"]
    if not quantity:
        return []
    expires = draft.entry_expires_at
    if draft.horizon == "intraday":
        bounds = session_bounds(now)
        if bounds is None:
            raise ValueError("No regular session for an intraday package")
        deadline = bounds[1] - timedelta(minutes=5)
        expires = min(expires, deadline) if expires else deadline
    tif = "GTD" if expires else "DAY"
    entry = {"action": "BUY", "order_type": "STP LMT" if draft.trigger else "LMT", "limit": str(draft.entry),
             "trigger": str(draft.trigger) if draft.trigger else None, "tif": tif,
             "expires_at": expires.isoformat() if expires else None}
    if draft.instrument == "option":
        return [{**entry, "role": "entry", "order_ref": base + ":entry", "quantity": quantity, "transmit": True}]
    lots = [quantity] if len(draft.targets) == 1 else [quantity // 2, quantity - quantity // 2]
    legs = []
    for i, (amount, target) in enumerate(zip(lots, draft.targets)):
        if not amount:
            continue
        parent = f"lot{i}_entry"
        legs.append({**entry, "role": parent, "order_ref": base + ":" + parent, "quantity": amount, "transmit": False})
        for role, order_type, price in (("target", "LMT", target), ("stop", "STP", draft.stop)):
            name = f"lot{i}_{role}"
            legs.append({"role": name, "order_ref": base + ":" + name, "action": "SELL", "order_type": order_type,
                         "quantity": amount, "price": str(price), "parent_role": parent, "tif": "GTC",
                         "transmit": role == "stop" and draft.horizon != "intraday"})
        if draft.horizon == "intraday":
            bounds = session_bounds(now)
            if bounds is None:
                raise ValueError("No regular session for an intraday package")
            # Early closes use five minutes before that session's actual close.
            exit_at = bounds[1] - timedelta(minutes=5)
            name = f"lot{i}_time"
            legs.append({"role": name, "order_ref": base + ":" + name, "action": "SELL", "order_type": "MKT",
                         "quantity": amount, "parent_role": parent, "tif": "GTC", "transmit": True,
                         "time_condition": exit_at.astimezone(ET).strftime("%Y%m%d %H:%M:%S US/Eastern")})
    return legs


class PlanEngine:
    def __init__(self, db, adapter, *, now=None):
        self.db, self.adapter = db, adapter
        self.now = now or (lambda: datetime.now(timezone.utc))

    async def settings(self):
        raw = await self.db.get_setting("orbit.engine.guardrails")
        return GuardSettings.model_validate_json(raw) if raw else GuardSettings()

    async def plan(self, plan_id, revision=None):
        plan = await self.db.engine_plan(plan_id)
        if plan is None:
            raise KeyError("Plan not found")
        if revision is not None and plan["revision"] != revision:
            raise PlanConflict("Stale plan revision")
        return plan

    async def size_draft(self, draft):
        """Contract-verified sizing without a quote, order registration, or send."""
        metadata = await self.adapter.contract_metadata(draft.conid)
        expected = "OPT" if draft.instrument == "option" else "STK"
        if metadata.get("secType") != expected or metadata.get("currency") != "USD":
            raise ValueError("Only verified USD stock and long single-leg option contracts are supported")
        if expected == "OPT" and (number(metadata.get("multiplier")) != 100 or metadata.get("right") not in {"C", "P"}):
            raise ValueError("Only standard 100-share long calls/puts are supported")
        return {"sizing": sizing(draft, number(metadata.get("min_tick"))),
                "symbol": metadata.get("symbol"), "conid": draft.conid,
                "instrument": draft.instrument, "right": metadata.get("right"),
                "expiry": metadata.get("expiry"),
                "strike": metadata.get("strike"), "order_submission": False}

    async def risk_proposal(self, request):
        items = []
        for selection in request.plans:
            plan = await self.plan(selection.plan_id, selection.revision)
            draft = PlanDraft.model_validate({**plan["draft"], "risk_budget": request.risk_budget})
            sized = await self.size_draft(draft)
            items.append({"plan": plan, "draft": draft.model_dump(mode="json"), **sized})
        return {"items": items}

    async def accept_risk(self, request):
        proposal = await self.risk_proposal(request)
        changes = [(item["plan"]["id"], item["plan"]["revision"], item["draft"]) for item in proposal["items"]]
        return {"items": await self.db.save_engine_plans_atomic(changes)}

    async def watch_status(self, plan_id):
        plan = await self.plan(plan_id)
        draft = PlanDraft.model_validate(plan["draft"])
        if not draft.watching:
            raise PlanConflict("This plan is not being watched")
        metadata = await self.adapter.contract_metadata(draft.conid)
        quote = await self.adapter.get_quote(draft.conid, contract_info=metadata)
        now = self.now()
        quality = quote_quality(quote.received_at, quote.market_data_type, quote.bid, quote.ask, now=now)
        policy = await self.settings()
        reference = draft.trigger or draft.entry
        status, distance = "unavailable", None
        if quality["entry_data_eligible"]:
            ask = number(quote.ask)
            distance = reference - ask
            status = ("past_limit" if ask > draft.entry else "at_entry" if ask >= reference else
                      "near" if distance <= policy.chase else "waiting")
        await self.plan(plan_id, plan["revision"])
        bounds = session_bounds(now)
        return {"revision": plan["revision"], "status": status, "distance": str(distance) if distance is not None else None,
                "reference": str(reference), "near_threshold": str(policy.chase), "checked_at": now.isoformat(),
                "market_data_type": quote.market_data_type, "quote": quality,
                "regular_hours": bool(bounds and bounds[0] <= now < bounds[1]), "order_submission": False}

    async def reconcile(self):
        await self.adapter.flush_storage()
        policies = await self.settings()
        plans = {p["id"]: p for p in await self.db.engine_plans()}
        refs = {r["order_ref"]: r for r in await self.db.engine_order_refs()}
        grouped, unmatched, inconsistent = {}, 0, False
        today = self.now().astimezone(ET).date()
        for fill in await self.db.broker_executions():
            ref = refs.get(fill.get("order_ref"))
            leg = json.loads(ref["payload"]) if ref else None
            valid = ref and fill.get("conid") == leg["conid"] and hashlib.sha256(str(fill.get("account", "")).encode()).hexdigest() == ref["account_hash"]
            if not valid:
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
        states, cooldown = [], None
        loss, incomplete = Decimal(0), inconsistent
        for plan_id, fills in grouped.items():
            filled_by_ref = {}
            bought, sold, cash, fees = (Decimal(0) for _ in range(4))
            unknown, executions, last = False, [], None
            draft = PlanDraft.model_validate(plans[plan_id]["draft"])
            multiplier = 100 if draft.instrument == "option" else 1
            for fill in sorted(fills, key=lambda f: (f.get("executed_at") or "", f["execution_id"])):
                try:
                    quantity, price = number(fill["quantity"]), number(fill["price"])
                    when = datetime.fromisoformat(fill["executed_at"])
                    if when.tzinfo is None or when > self.now() or quantity <= 0 or quantity % 1 or price <= 0 or fill["side"] not in {"BOT", "SLD"} or fill.get("currency") != "USD":
                        raise ValueError("Invalid execution")
                    leg = json.loads(refs[fill["order_ref"]]["payload"])
                    total = filled_by_ref.get(fill["order_ref"], Decimal(0)) + quantity
                    filled_by_ref[fill["order_ref"]] = total
                    if total > leg["quantity"] or fill["side"] != ("BOT" if leg["action"] == "BUY" else "SLD"):
                        raise ValueError("Execution does not match registered order")
                    if fill["side"] == "BOT":
                        bought += quantity
                        cash -= quantity * price * multiplier
                    else:
                        sold += quantity
                        cash += quantity * price * multiplier
                        last = when
                    commission = fill.get("commission")
                    if not commission or commission.get("currency") != "USD":
                        unknown = True
                    else:
                        fees += number(commission["amount"])
                    if "_stop" in fill["order_ref"] and fill["side"] == "SLD":
                        deadline = when + timedelta(minutes=policies.cooldown_minutes)
                        cooldown = max(cooldown, deadline) if cooldown else deadline
                    executions.append({k: fill[k] for k in ("execution_id", "order_ref", "executed_at", "quantity", "price", "side")})
                except (ValueError, KeyError, TypeError):
                    unknown = True
            if sold > bought:
                unknown = True
            closed = bought > 0 and bought == sold
            net = cash - fees if closed and not unknown else None
            if closed and last and last.astimezone(ET).date() == today:
                if net is None:
                    incomplete = True
                else:
                    loss += max(Decimal(0), -net)
            if unknown:
                incomplete = True
            states.append({"plan_id": plan_id, "bought": str(bought), "sold": str(sold),
                           "open_quantity": str(bought - sold), "status": "unresolved" if unknown else "closed" if closed else "open",
                           "net_realized": str(net) if net is not None else None,
                           "closed_at": last.isoformat() if closed and last else None, "executions": executions})
        open_refs = [o.order_ref for o in getattr(self.adapter.get_reconciliation(), "open_orders", []) if o.order_ref in refs]
        await self.db.record_engine_reconciliation(states, cooldown.astimezone(timezone.utc).isoformat() if cooldown else None, open_refs)
        return {"trades": states, "unmatched_execution_count": unmatched, "realized_loss_today": str(loss),
                "incomplete": incomplete, "cooldown_until": await self.db.engine_cooldown()}

    async def preview(self, plan_id, revision):
        plan = await self.plan(plan_id, revision)
        draft = PlanDraft.model_validate(plan["draft"])
        self.adapter.assert_paper_identity()
        metadata = await self.adapter.contract_metadata(draft.conid)
        expected = "OPT" if draft.instrument == "option" else "STK"
        if metadata.get("secType") != expected or metadata.get("currency") != "USD":
            raise ValueError("Only verified USD stock and long single-leg option contracts are supported")
        if expected == "OPT" and (number(metadata.get("multiplier")) != 100 or metadata.get("right") not in {"C", "P"}):
            raise ValueError("Only standard 100-share long calls/puts are supported")
        size = sizing(draft, number(metadata.get("min_tick")))
        policy = await self.settings()
        ledger = await self.reconcile()
        quote = await self.adapter.get_quote(draft.conid, contract_info=metadata)
        account = await self.adapter.entry_account_snapshot()
        now = self.now()
        quality = quote_quality(quote.received_at, quote.market_data_type, quote.bid, quote.ask, now=now)
        reasons = []
        if not quality["entry_data_eligible"]:
            reasons.append("quote_not_eligible")
        if quote.bid is not None and quote.ask is not None:
            if number(quote.ask) - number(quote.bid) > policy.max_spread:
                reasons.append("spread")
            if number(quote.ask) > draft.entry:
                reasons.append("chase_limit")
        if draft.trigger is not None and draft.entry - draft.trigger > policy.chase:
            reasons.append("chase_budget")
        if draft.risk_budget > policy.max_risk:
            reasons.append("max_risk")
        if size["quantity"] == 0:
            reasons.append("risk_budget_too_small")
        if ledger["incomplete"]:
            reasons.append("unresolved_executions_or_commissions")
        if number(ledger["realized_loss_today"]) >= policy.daily_loss_limit:
            reasons.append("daily_loss")
        if ledger["cooldown_until"] and datetime.fromisoformat(ledger["cooldown_until"]) > now:
            reasons.append("cooldown")
        bounds = session_bounds(now)
        if bounds is None or not bounds[0] <= now < bounds[1]:
            reasons.append("outside_regular_hours")
        if draft.horizon == "intraday" and datetime.fromisoformat(plan["created_at"]).astimezone(ET).date() != now.astimezone(ET).date():
            reasons.append("intraday_plan_needs_today_revision")
        if draft.horizon == "intraday" and bounds and now >= bounds[1] - timedelta(minutes=5):
            reasons.append("time_exit_reached")
        if draft.entry_expires_at and draft.entry_expires_at <= now:
            reasons.append("entry_expired")
        buying_power = account.get("summary", {}).get("BuyingPower", {})
        try:
            observed = datetime.fromisoformat(account["received_at"])
            if account.get("summary_freshness") != "fresh" or observed.tzinfo is None or not 0 <= (now - observed).total_seconds() <= 5:
                reasons.append("buying_power_stale")
        except (ValueError, KeyError, TypeError):
            reasons.append("buying_power_unknown")
        try:
            if buying_power.get("currency") != "USD":
                reasons.append("buying_power_unknown")
            elif number(buying_power.get("value")) < number(size["notional"]):
                reasons.append("buying_power")
        except ValueError:
            reasons.append("buying_power_unknown")
        positions = self.adapter.get_reconciliation().positions
        if any(p.conid == draft.conid and p.position != 0 for p in positions):
            reasons.append("existing_position_no_averaging")
        self.adapter.assert_paper_identity()
        await self.plan(plan_id, revision)
        legs = package(plan, size, now=now) if bounds or draft.horizon == "swing" else []
        for leg in legs:
            leg["conid"] = draft.conid
        account_hash = hashlib.sha256(self.adapter.assert_paper_identity().encode()).hexdigest()
        await self.db.register_engine_orders(plan_id, revision, legs, account_hash)
        return {"plan": plan, "sizing": size, "legs": legs, "eligible": not reasons, "blocks": reasons,
                "quote": quality, "market_data_type": quote.market_data_type,
                "capabilities": {"order_submission": False, "option_brackets": False,
                                 "stop_changes": "parent-linked brackets only; explicit OCA edits disabled"},
                "execution_note": "Phase 2 preview only. Phase 5 adds human-confirmed submission with fresh guard checks."}

