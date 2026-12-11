import asyncio
from uuid import uuid4

import pytest

from exceptions import IBKRConnectionError
from models.chart_plan_draft import ChartDraftFields, ChartDraftSave, ChartDraftSize
from services.chart_plan_drafts import ChartPlanDrafts
from services.db import DatabaseService
from services.plan_store import PlanConflict


class Broker:
    online = False
    paper = True

    def assert_paper_identity(self):
        from services.tws_errors import TwsPlaceOrderGuardError
        if not self.online or not self.paper:
            raise TwsPlaceOrderGuardError("Paper account required")
        return "DU123456"

    async def contract_metadata(self, conid):
        if not self.online:
            raise IBKRConnectionError("Fixture disconnected")
        return {"symbol": "NVDA", "min_tick": "0.01", "secType": "STK", "currency": "USD"}


def request(based_on=None, **overrides):
    fields = {"symbol": "NVDA", "conid": 123, "entry": "100", "stop": "95",
              "riskBudget": "500", "targets": ["110"], **overrides}
    return ChartDraftSave(basedOn=based_on, fields=ChartDraftFields(**fields))


async def test_offline_draft_reopens_and_converts_once(tmp_path):
    path = str(tmp_path / "orbit.db")
    db = DatabaseService(path)
    await db.initialize()
    broker = Broker()
    draft_id = str(uuid4())
    first = await ChartPlanDrafts(db, broker).save(draft_id, request())
    assert first["status"] == "working"
    assert "Verification pending" in first["reason"]
    assert await db.engine_plan(draft_id) is None
    await db.close()

    db = DatabaseService(path)
    await db.initialize()
    try:
        service = ChartPlanDrafts(db, broker)
        assert await db.chart_plan_drafts() == [first["draft"]]
        with pytest.raises(PlanConflict):
            await service.save(draft_id, request(stop="96"))
        broker.online = True
        finished = request(first["draft"]["revision"])
        first_save, retry = await asyncio.gather(service.save(draft_id, finished), service.save(draft_id, finished))
        assert first_save == retry
        assert first_save["status"] == "verified"
        assert await db.chart_plan_drafts() == []
        assert len(await db.engine_revisions(draft_id)) == 1
        assert await db.engine_plan(draft_id) == first_save["plan"]
    finally:
        await db.close()


async def test_inline_stock_size_needs_no_target_and_checks_tick():
    broker = Broker()
    service = ChartPlanDrafts(None, broker)
    request = ChartDraftSize(conid=123, entry="100", stop="95", riskBudget="500")
    with pytest.raises(IBKRConnectionError):
        await service.size(request)
    broker.online = True
    assert (await service.size(request))["quantity"] == 100
    with pytest.raises(ValueError, match="tick size"):
        await service.size(request.model_copy(update={"stop": request.stop / 3}))
    with pytest.raises(ValueError, match="below the entry"):
        await service.size(request.model_copy(update={"stop": request.entry}))

async def test_discard_working_draft_is_revision_scoped_and_idempotent(tmp_path):
    from services.plan_store import ChartDraftNotFound

    db = DatabaseService(str(tmp_path / "orbit.db"))
    await db.initialize()
    try:
        broker = Broker()
        service = ChartPlanDrafts(db, broker)
        draft_id = str(uuid4())
        saved = await service.save(draft_id, request())
        rev = saved["draft"]["revision"]

        with pytest.raises(PlanConflict):
            await db.discard_chart_plan_draft(draft_id, rev + 1)

        await db.discard_chart_plan_draft(draft_id, rev)
        await db.discard_chart_plan_draft(draft_id, rev)
        assert await db.chart_plan_drafts() == []

        with pytest.raises(PlanConflict, match="discarded"):
            await service.save(draft_id, request(rev, stop="96"))

        with pytest.raises(ChartDraftNotFound):
            await db.discard_chart_plan_draft(str(uuid4()), 1)

        broker.online = True
        verified_id = str(uuid4())
        verified = await service.save(verified_id, request())
        assert verified["status"] == "verified"
        with pytest.raises(PlanConflict, match="already been verified"):
            await db.discard_chart_plan_draft(verified_id, 1)
    finally:
        await db.close()


async def test_paper_only_draft_cannot_drop_restriction_and_persists_to_plan(tmp_path):
    db = DatabaseService(str(tmp_path / "orbit.db"))
    await db.initialize()
    try:
        broker = Broker()
        service = ChartPlanDrafts(db, broker)
        draft_id = str(uuid4())
        saved = await service.save(draft_id, request(paperOnly=True))
        assert saved["status"] == "working"
        assert saved["draft"]["fields"]["paperOnly"] is True

        with pytest.raises(PlanConflict, match="paper-only"):
            await service.save(draft_id, request(saved["draft"]["revision"], paperOnly=False))

        broker.online = True
        broker.paper = False
        blocked = await service.save(draft_id, request(saved["draft"]["revision"], paperOnly=True, stop="96"))
        assert blocked["status"] == "working"
        assert "verified IBKR Paper" in blocked["reason"]

        broker.paper = True
        verified = await service.save(draft_id, request(blocked["draft"]["revision"], paperOnly=True, stop="96"))
        assert verified["status"] == "verified"
        assert verified["plan"]["draft"]["paper_only"] is True
    finally:
        await db.close()
