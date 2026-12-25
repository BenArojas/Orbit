"""Deterministic plans, sizing, packages, paper preflight, and human-confirmed paper submission."""
from datetime import datetime, timezone

from models.plan_engine import GuardSettings, PlanDraft
from services.plan_guardrails import cancel_armed_entry as _cancel_armed_entry_impl
from services.plan_guardrails import enforce_armed_guardrails as _enforce_armed_guardrails_impl
from services.plan_ledger import reconcile_ledger
from services.plan_order_status import order_status, order_statuses_for_plans
from services.plan_packaging import sizing as _sizing
from services.plan_preflight import evaluate_plan, prewarm_plan, verify_engine_contract
from services.plan_store import PlanConflict
from services.plan_submission import submit_plan
from services.plan_values import ET as _ET, number as _number
from services.plan_watch import watch_status, watch_updates


class PlanEngine:
    def __init__(self, db, adapter, *, now=None):
        self.db, self.adapter = db, adapter
        self.now = now or (lambda: datetime.now(timezone.utc))
        self._settings_cache: tuple[int | None, GuardSettings] | None = None

    async def settings(self):
        write_seq = getattr(self.db, "_write_seq", None)
        if write_seq is not None and self._settings_cache and self._settings_cache[0] == write_seq:
            return self._settings_cache[1]
        raw = await self.db.get_setting("orbit.engine.guardrails")
        parsed = GuardSettings.model_validate_json(raw) if raw else GuardSettings()
        if write_seq is not None:
            self._settings_cache = (write_seq, parsed)
        return parsed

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
        short_meta = (
            await self.adapter.contract_metadata(draft.spread.short_conid)
            if draft.instrument == "option_spread" and draft.spread is not None
            else None
        )
        verify_engine_contract(metadata, draft, short_metadata=short_meta)
        tick = _number("0.01") if draft.instrument == "option_spread" else _number(metadata.get("min_tick"))
        return {"sizing": _sizing(draft, tick),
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
        return await watch_status(self, plan_id)

    def watch_updates(self, plan_id: str, revision: int):
        return watch_updates(self, plan_id, revision)

    def _adapter_connected(self) -> bool:
        checker = getattr(self.adapter, "is_connected", None)
        return True if checker is None else bool(checker())

    async def reconcile(self):
        cache = getattr(self.adapter, "_ledger_cache", None)
        if cache is not None:
            return await cache.get_or_reconcile(self)
        return await reconcile_ledger(self)

    async def prewarm(self, plan_id: str, revision: int) -> dict:
        return await prewarm_plan(self, plan_id, revision)

    async def _evaluate_plan(self, plan_id, revision, *, register_orders: bool):
        return await evaluate_plan(self, plan_id, revision, register_orders=register_orders)

    async def preview(self, plan_id, revision):
        *_, payload = await self._evaluate_plan(plan_id, revision, register_orders=True)
        payload["order_state"] = await self.plan_order_status(plan_id)
        return payload

    async def plan_order_status(self, plan_id, *, refresh: bool = False):
        return await order_status(self, plan_id, refresh=refresh)

    async def plan_order_statuses(self, plans):
        return await order_statuses_for_plans(self, plans)

    async def submit(self, plan_id, revision, idempotency_key):
        return await submit_plan(self, plan_id, revision, idempotency_key)

    async def cancel_armed_entry(self, plan_id, *, reason: str = "owner_cancel", guardrail_reasons=None):
        return await _cancel_armed_entry_impl(self, plan_id, reason=reason, guardrail_reasons=guardrail_reasons)

    async def enforce_armed_guardrails(self):
        return await _enforce_armed_guardrails_impl(self)
