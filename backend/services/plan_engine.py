"""Deterministic plans, sizing, packages, paper preflight, and human-confirmed paper submission."""
import json
import hashlib
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from uuid import uuid4
from zoneinfo import ZoneInfo

import exchange_calendars as xcals

from exceptions import IBKRConnectionError, IBKRError
from models.plan_engine import GuardSettings, PlanDraft
from services.market_data_quality import quote_quality
from services.plan_store import PlanConflict
from services.tws_broker_adapter import EngineSubmissionInterruptedError, TwsPlaceOrderGuardError

ET = ZoneInfo("America/New_York")


class PlanBlockedError(ValueError):
    def __init__(self, blocks: list[str], preview: dict) -> None:
        super().__init__("Plan blocked by send-time guardrails")
        self.blocks = blocks
        self.preview = preview


class PlanSubmissionInterruptedError(RuntimeError):
    def __init__(self, message: str, *, order_state: dict) -> None:
        super().__init__(message)
        self.order_state = order_state


def is_entry_role(role: str) -> bool:
    return role == "entry" or role.endswith("_entry")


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
        return {"items": await self.db.save_engine_plans_atomic(changes, now=self.now())}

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

    def _adapter_connected(self) -> bool:
        checker = getattr(self.adapter, "is_connected", None)
        return True if checker is None else bool(checker())

    async def _evaluate_plan(self, plan_id, revision, *, register_orders: bool):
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
        if getattr(self.adapter, "_kill_switch_active", False):
            reasons.append("kill_switch_active")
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
        account_id = self.adapter.assert_paper_identity()
        await self.plan(plan_id, revision)
        legs = package(plan, size, now=now) if bounds or draft.horizon == "swing" else []
        for leg in legs:
            leg["conid"] = draft.conid
        account_hash = hashlib.sha256(account_id.encode()).hexdigest()
        if register_orders:
            await self.db.register_engine_orders(plan_id, revision, legs, account_hash)
        payload = {
            "plan": plan, "sizing": size, "legs": legs, "eligible": not reasons, "blocks": reasons,
            "quote": quality, "market_data_type": quote.market_data_type, "checked_at": now.isoformat(),
            "capabilities": {
                "order_submission": True, "paper_only": True, "option_brackets": False,
                "stop_changes": "parent-linked brackets only; explicit OCA edits disabled",
                "single_parent_partial_fill_verified": False,
            },
            "execution_note": (
                "Long single-leg option entry only. Full premium at risk; no bracket, automatic stop, or automatic target. Close manually."
                if draft.instrument == "option"
                else "Preflight snapshot only. Hold 0.4 s to submit this exact revision to your paper account; all guards re-check at send time."
            ),
        }
        return plan, draft, metadata, size, legs, reasons, account_hash, payload

    async def preview(self, plan_id, revision):
        *_, payload = await self._evaluate_plan(plan_id, revision, register_orders=True)
        payload["order_state"] = await self.plan_order_status(plan_id)
        return payload

    async def plan_order_status(self, plan_id, *, refresh: bool = False):
        await self.plan(plan_id)
        orders = await self.db.engine_plan_orders(plan_id)
        events = await self.db.engine_plan_events(plan_id)
        submitted_rows = [o for o in orders if o["submitted"]]
        sub_events = [e for e in events if e["kind"] == "submission"]
        latest_sub = sub_events[-1] if sub_events else None
        active_sub = latest_sub and latest_sub["payload"].get("status") != "rejected"
        if not submitted_rows and not active_sub:
            return {
                "status": "not_submitted", "connected": self._adapter_connected(), "can_cancel": False,
                "open_orders": [], "at_broker_refs": [], "guardrail_reasons": [], "message": None,
            }
        submitted_legs = [json.loads(o["payload"]) for o in submitted_rows]
        all_refs = {leg["order_ref"] for leg in submitted_legs}
        entry_refs = {leg["order_ref"] for leg in submitted_legs if is_entry_role(leg["role"])}
        if not self._adapter_connected():
            return {
                "status": "disconnected_at_broker", "connected": False, "can_cancel": False,
                "open_orders": [], "at_broker_refs": sorted(all_refs), "guardrail_reasons": [],
                "message": "Gateway is disconnected. Submitted orders may still be resting at IBKR; Orbit cannot cancel or verify them until it reconnects.",
            }
        if refresh:
            refresher = getattr(self.adapter, "refresh_open_orders", None)
            if refresher is not None:
                await refresher()
            await self.reconcile()
        recon = self.adapter.get_reconciliation()
        open_orders = [
            {"order_id": o.order_id, "order_ref": o.order_ref, "status": o.status,
             "side": o.side, "quantity": o.quantity, "order_type": o.order_type}
            for o in getattr(recon, "open_orders", []) if o.order_ref in all_refs
        ]
        open_entry_orders = [o for o in open_orders if o["order_ref"] in entry_refs]
        executions = [e for e in await self.db.broker_executions() if e.get("order_ref") in all_refs]
        bought = sum((number(e["quantity"]) for e in executions if e.get("side") == "BOT"), Decimal(0))
        sold = sum((number(e["quantity"]) for e in executions if e.get("side") == "SLD"), Decimal(0))
        if latest_sub and latest_sub["payload"].get("status") in {"in_flight", "interrupted"}:
            sub_rev = latest_sub["payload"]["revision"]
            if open_orders or executions:
                await self.db.finalize_engine_submission(
                    latest_sub["event_id"], plan_id, sub_rev, "reconciled_submitted",
                    {"reconciled_open_orders": open_orders, "reconciled_executions": len(executions)},
                )
                latest_sub["payload"]["status"] = "reconciled_submitted"
            elif refresh:
                await self.db.finalize_engine_submission(
                    latest_sub["event_id"], plan_id, sub_rev, "interrupted_reconciled_none",
                    {"reconciled_open_orders": [], "reconciled_executions": 0},
                )
                latest_sub["payload"]["status"] = "interrupted_reconciled_none"

        sub_index = max((i for i, e in enumerate(events) if e["kind"] == "submission"), default=-1)
        post_cancels = [e for i, e in enumerate(events) if i > sub_index and e["kind"] in {"entry_canceled", "guardrail_canceled"}]
        latest_cancel = post_cancels[-1] if post_cancels else None

        if open_entry_orders:
            status = "partially_filled" if bought > 0 else "armed"
            message = (
                f"Partially filled ({bought} filled); remaining armed entry can be canceled."
                if bought > 0 else "Armed at IBKR paper account. Cancel armed entry is one click."
            )
            return {
                "status": status, "connected": True, "can_cancel": True, "open_orders": open_orders,
                "at_broker_refs": sorted(all_refs), "guardrail_reasons": [], "message": message,
            }
        if bought > sold:
            return {
                "status": "open", "connected": True, "can_cancel": False, "open_orders": open_orders,
                "at_broker_refs": sorted(all_refs), "guardrail_reasons": [],
                "message": f"Position open ({bought - sold} remaining).",
            }
        if bought > 0 and bought == sold:
            return {
                "status": "closed", "connected": True, "can_cancel": False, "open_orders": open_orders,
                "at_broker_refs": sorted(all_refs), "guardrail_reasons": [], "message": "Trade closed.",
            }
        if latest_cancel and latest_cancel["kind"] == "guardrail_canceled":
            reasons = latest_cancel["payload"].get("guardrail_reasons", [])
            return {
                "status": "guardrail_canceled", "connected": True, "can_cancel": False, "open_orders": [],
                "at_broker_refs": sorted(all_refs), "guardrail_reasons": reasons,
                "message": "Armed entry was canceled automatically because a guardrail tripped.",
            }
        if latest_cancel and latest_cancel["kind"] == "entry_canceled":
            return {
                "status": "canceled", "connected": True, "can_cancel": False, "open_orders": [],
                "at_broker_refs": sorted(all_refs), "guardrail_reasons": [],
                "message": "Armed entry canceled.",
            }
        sub_status = latest_sub["payload"].get("status") if latest_sub else None
        if sub_status in {"in_flight", "interrupted"}:
            return {
                "status": "interrupted", "connected": True, "can_cancel": False, "open_orders": [],
                "at_broker_refs": sorted(all_refs), "guardrail_reasons": [],
                "message": "Submission was interrupted. Refresh order status to reconcile with IBKR before taking action.",
            }
        if sub_status == "interrupted_reconciled_none":
            return {
                "status": "interrupted_reconciled_none", "connected": True, "can_cancel": False, "open_orders": [],
                "at_broker_refs": sorted(all_refs), "guardrail_reasons": [],
                "message": "Reconciled after interruption: no open orders or fills were found at IBKR. Review a fresh plan if you still want to trade.",
            }
        return {
            "status": "inactive", "connected": True, "can_cancel": False, "open_orders": open_orders,
            "at_broker_refs": sorted(all_refs), "guardrail_reasons": [], "message": "No open entry orders remain at IBKR.",
        }

    async def submit(self, plan_id, revision, idempotency_key):
        plan = await self.plan(plan_id, revision)
        existing_events = [
            e for e in await self.db.engine_plan_events(plan_id)
            if e["kind"] == "submission"
            and e["payload"].get("revision") == revision
            and e["payload"].get("idempotency_key") == idempotency_key
        ]
        if existing_events:
            existing = existing_events[-1]["payload"]
            if existing.get("status") in {"submitted", "reconciled_submitted"}:
                return {
                    "plan": plan, "legs": existing.get("broker_legs", existing.get("legs", [])),
                    "idempotency_key": idempotency_key, "duplicate": True,
                    "order_state": await self.plan_order_status(plan_id),
                }
            if existing.get("status") in {"in_flight", "interrupted"}:
                state = await self.plan_order_status(plan_id, refresh=self._adapter_connected())
                if state["status"] in {"armed", "partially_filled", "open", "closed"}:
                    return {
                        "plan": plan, "legs": state["open_orders"],
                        "idempotency_key": idempotency_key, "duplicate": True, "order_state": state,
                    }
                if state["status"] == "disconnected_at_broker":
                    raise PlanSubmissionInterruptedError(
                        "Submission was interrupted while Gateway was disconnected. Reconnect to reconcile before retrying; nothing new was sent.",
                        order_state=state,
                    )
                raise PlanConflict("Previous submission attempt was interrupted and reconciled with no live broker orders. Create a fresh plan to retry.")

        plan, draft, metadata, size, legs, reasons, account_hash, evaluation = await self._evaluate_plan(
            plan_id, revision, register_orders=False,
        )
        if reasons:
            raise PlanBlockedError(reasons, evaluation)
        if not legs:
            raise PlanBlockedError(["risk_budget_too_small"], evaluation)

        # Belt-and-suspenders check against already-live broker orders for this plan.
        existing_open = {
            o.order_ref for o in getattr(self.adapter.get_reconciliation(), "open_orders", [])
        }
        if any(leg["order_ref"] in existing_open for leg in legs):
            raise PlanConflict("Broker already has open orders for this plan; reconcile its status.")

        claim = await self.db.claim_engine_submission(plan_id, revision, legs, account_hash, idempotency_key)
        if claim["action"] == "existing":
            ev = claim["event"]
            if ev.get("status") in {"submitted", "reconciled_submitted"}:
                return {
                    "plan": plan, "legs": ev.get("broker_legs", ev.get("legs", [])),
                    "idempotency_key": idempotency_key, "duplicate": True,
                    "order_state": await self.plan_order_status(plan_id),
                }
            raise PlanConflict("This submission key is already recorded; reconcile status before retrying.")

        try:
            broker_legs = await self.adapter.submit_engine_package(conid=draft.conid, metadata=metadata, legs=legs)
        except TwsPlaceOrderGuardError as exc:
            await self.db.finalize_engine_submission(
                claim["event_id"], plan_id, revision, "rejected", {"error": exc.error_code}, release_orders=True,
            )
            raise
        except (EngineSubmissionInterruptedError, IBKRError, TimeoutError, OSError, RuntimeError) as exc:
            await self.db.finalize_engine_submission(
                claim["event_id"], plan_id, revision, "interrupted",
                {"error": str(exc), "sent_refs": getattr(exc, "sent_refs", [])},
                release_orders=False,
            )
            state = await self.plan_order_status(plan_id)
            raise PlanSubmissionInterruptedError(
                "Submission was interrupted. Reconnect Gateway to reconcile order status at IBKR; nothing else was sent.",
                order_state=state,
            ) from None

        await self.db.finalize_engine_submission(
            claim["event_id"], plan_id, revision, "submitted",
            {"broker_legs": broker_legs, "submitted_at": self.now().isoformat()},
            release_orders=False,
        )
        return {
            "plan": plan, "sizing": size, "legs": broker_legs,
            "idempotency_key": idempotency_key, "duplicate": False,
            "order_state": await self.plan_order_status(plan_id),
        }

    async def cancel_armed_entry(self, plan_id, *, reason: str = "owner_cancel", guardrail_reasons=None):
        await self.plan(plan_id)
        if not self._adapter_connected():
            raise IBKRConnectionError(
                "Gateway is disconnected. Submitted orders may still be resting at IBKR and Orbit cannot cancel them until it reconnects."
            )
        self.adapter.assert_paper_identity()
        refresher = getattr(self.adapter, "refresh_open_orders", None)
        if refresher is not None:
            await refresher()
        orders = await self.db.engine_plan_orders(plan_id)
        entry_refs = {
            json.loads(o["payload"])["order_ref"]
            for o in orders if o["submitted"] and is_entry_role(json.loads(o["payload"])["role"])
        }
        open_entries = [
            o for o in getattr(self.adapter.get_reconciliation(), "open_orders", [])
            if o.order_ref in entry_refs
        ]
        if not open_entries:
            raise PlanConflict("No open armed entry order to cancel for this plan.")
        canceled = [
            self.adapter.cancel_engine_order(order.order_id, expected_order_ref=order.order_ref)
            for order in open_entries
        ]
        kind = "guardrail_canceled" if guardrail_reasons else "entry_canceled"
        await self.db.record_engine_event(
            f"{kind}:{plan_id}:{uuid4().hex}", plan_id, kind,
            {"reason": reason, "guardrail_reasons": list(guardrail_reasons or []),
             "canceled": canceled, "at": self.now().isoformat()},
        )
        return {"plan_id": plan_id, "canceled": canceled, "order_state": await self.plan_order_status(plan_id)}

    async def enforce_armed_guardrails(self):
        now = self.now()
        plans = await self.db.engine_plans()
        if not self._adapter_connected():
            disconnected = []
            for plan in plans:
                state = await self.plan_order_status(plan["id"])
                if state["status"] == "disconnected_at_broker":
                    disconnected.append(plan["id"])
            return {
                "checked_at": now.isoformat(), "connected": False, "canceled": [],
                "disconnected_plans": disconnected,
                "message": "Gateway is disconnected. Armed orders at IBKR cannot be canceled until Orbit reconnects." if disconnected else None,
            }
        policy = await self.settings()
        ledger = await self.reconcile()
        bounds = session_bounds(now)
        global_blocks = []
        if getattr(self.adapter, "_kill_switch_active", False):
            global_blocks.append("kill_switch_active")
        if ledger["incomplete"]:
            global_blocks.append("unresolved_executions_or_commissions")
        if number(ledger["realized_loss_today"]) >= policy.daily_loss_limit:
            global_blocks.append("daily_loss")
        if ledger["cooldown_until"] and datetime.fromisoformat(ledger["cooldown_until"]) > now:
            global_blocks.append("cooldown")
        if bounds is None or not bounds[0] <= now < bounds[1]:
            global_blocks.append("outside_regular_hours")

        open_orders = getattr(self.adapter.get_reconciliation(), "open_orders", [])
        open_refs = {o.order_ref for o in open_orders}
        executions = await self.db.broker_executions()
        filled_refs = {e.get("order_ref") for e in executions}
        canceled = []
        for plan in plans:
            orders = await self.db.engine_plan_orders(plan["id"])
            entry_refs = {
                json.loads(o["payload"])["order_ref"]
                for o in orders if o["submitted"] and is_entry_role(json.loads(o["payload"])["role"])
            }
            if not (entry_refs & open_refs):
                continue
            if entry_refs & filled_refs:
                continue  # Partially filled remainder requires explicit owner action, not silent auto-cancel.
            draft = PlanDraft.model_validate(plan["draft"])
            blocks = list(global_blocks)
            if draft.risk_budget > policy.max_risk:
                blocks.append("max_risk")
            if draft.entry_expires_at and draft.entry_expires_at <= now:
                blocks.append("entry_expired")
            if draft.horizon == "intraday" and datetime.fromisoformat(plan["created_at"]).astimezone(ET).date() != now.astimezone(ET).date():
                blocks.append("intraday_plan_needs_today_revision")
            if draft.horizon == "intraday" and bounds and now >= bounds[1] - timedelta(minutes=5):
                blocks.append("time_exit_reached")
            if blocks:
                result = await self.cancel_armed_entry(plan["id"], reason="guardrail_trip", guardrail_reasons=blocks)
                canceled.append({"plan_id": plan["id"], "reasons": blocks, "canceled": result["canceled"]})
        return {"checked_at": now.isoformat(), "connected": True, "canceled": canceled, "disconnected_plans": []}

