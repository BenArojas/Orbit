"""Deterministic plans, sizing, packages, paper preflight, and human-confirmed paper submission."""
from datetime import datetime, timezone

from models.plan_engine import GuardSettings, PlanDraft
from services.market_data_quality import quote_quality
from services.plan_guardrails import cancel_armed_entry as _cancel_armed_entry_impl
from services.plan_guardrails import enforce_armed_guardrails as _enforce_armed_guardrails_impl
from services.plan_ledger import reconcile_ledger
from services.plan_order_status import order_status
from services.plan_packaging import session_bounds as _session_bounds, sizing as _sizing
from services.plan_preflight import evaluate_plan, verify_engine_contract
from services.plan_store import PlanConflict
from services.plan_submission import submit_plan
from services.plan_values import ET as _ET, number as _number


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
        verify_engine_contract(metadata, draft)
        return {"sizing": _sizing(draft, _number(metadata.get("min_tick"))),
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
            ask = _number(quote.ask)
            distance = reference - ask
            status = ("past_limit" if ask > draft.entry else "at_entry" if ask >= reference else
                      "near" if distance <= policy.chase else "waiting")
        await self.plan(plan_id, plan["revision"])
        bounds = _session_bounds(now)
        return {"revision": plan["revision"], "status": status, "distance": str(distance) if distance is not None else None,
                "reference": str(reference), "near_threshold": str(policy.chase), "checked_at": now.isoformat(),
                "market_data_type": quote.market_data_type, "quote": quality,
                "regular_hours": bool(bounds and bounds[0] <= now < bounds[1]), "order_submission": False}

    def _adapter_connected(self) -> bool:
        checker = getattr(self.adapter, "is_connected", None)
        return True if checker is None else bool(checker())

    async def reconcile(self):
        return await reconcile_ledger(self)

    async def _evaluate_plan(self, plan_id, revision, *, register_orders: bool):
        return await evaluate_plan(self, plan_id, revision, register_orders=register_orders)

    async def preview(self, plan_id, revision):
        *_, payload = await self._evaluate_plan(plan_id, revision, register_orders=True)
        payload["order_state"] = await self.plan_order_status(plan_id)
        return payload

    async def plan_order_status(self, plan_id, *, refresh: bool = False):
        return await order_status(self, plan_id, refresh=refresh)

    async def submit(self, plan_id, revision, idempotency_key):
        return await submit_plan(self, plan_id, revision, idempotency_key)

    async def cancel_armed_entry(self, plan_id, *, reason: str = "owner_cancel", guardrail_reasons=None):
        return await _cancel_armed_entry_impl(self, plan_id, reason=reason, guardrail_reasons=guardrail_reasons)

    async def enforce_armed_guardrails(self):
        return await _enforce_armed_guardrails_impl(self)
