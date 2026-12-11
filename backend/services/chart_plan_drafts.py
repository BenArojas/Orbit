from pydantic import ValidationError

from exceptions import IBKRError
from models.chart_plan_draft import ChartDraftSave, ChartDraftSize
from models.plan_engine import PlanDraft
from services.plan_packaging import chart_stock_sizing, sizing
from services.plan_preflight import verify_engine_contract
from services.plan_values import number
from services.tws_errors import TwsPlaceOrderGuardError

UNAVAILABLE = (IBKRError, TwsPlaceOrderGuardError, RuntimeError, TimeoutError, OSError)


class ChartPlanDrafts:
    def __init__(self, db, adapter):
        self.db = db
        self.adapter = adapter

    async def size(self, request: ChartDraftSize) -> dict:
        metadata = await self.adapter.contract_metadata(request.conid)
        verify_engine_contract(metadata, request)
        return chart_stock_sizing(request.entry, request.stop, request.riskBudget, number(metadata.get("min_tick")), direction=request.direction)

    async def save(self, draft_id: str, request: ChartDraftSave) -> dict:
        fields = request.fields
        ready, reason = await self._verified_plan(fields)
        payload = fields.model_dump(mode="json", exclude=None if fields.paperOnly else {"paperOnly"})
        return await self.db.save_chart_plan_draft(
            draft_id, request.basedOn, payload, ready, reason
        )

    async def _verified_plan(self, fields) -> tuple[dict | None, str | None]:
        if not all((fields.entry, fields.stop, fields.riskBudget, any(fields.targets))):
            return None, "Add an entry, stop, target and risk budget to complete this plan."
        if fields.paperOnly:
            try:
                self.adapter.assert_paper_identity()
            except TwsPlaceOrderGuardError:
                return None, "Connect a verified IBKR Paper account and save again to finish this plan."
        try:
            draft = PlanDraft(
                conid=fields.conid, entry=fields.entry, stop=fields.stop,
                risk_budget=fields.riskBudget, targets=[value for value in fields.targets if value],
                trigger=fields.trigger or None, horizon=fields.horizon, watching=fields.watching,
                playbook=fields.playbook, entry_expires_at=fields.entryExpiresAt,
                direction=fields.direction, execution_style=fields.executionStyle, paper_only=fields.paperOnly,
            )
            metadata = await self.adapter.contract_metadata(draft.conid)
            verify_engine_contract(metadata, draft)
            if metadata.get("symbol", "").upper() != fields.symbol:
                return None, "The broker returned a different stock. Open the correct chart to start a new draft."
            sizing(draft, number(metadata.get("min_tick")))
        except UNAVAILABLE:
            return None, "Verification pending. Reconnect IBKR and save again to finish this plan."
        except ValidationError as exc:
            message = exc.errors(include_url=False, include_context=False, include_input=False)[0]["msg"]
            return None, message.removeprefix("Value error, ")
        except ValueError as exc:
            return None, str(exc)
        return draft.model_dump(mode="json"), None
