from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from deps import get_db, get_tws_adapter
from models.chart_plan_draft import ChartDraftSave, ChartDraftSize
from services.chart_plan_drafts import UNAVAILABLE, ChartPlanDrafts
from services.plan_store import PlanConflict

router = APIRouter(prefix="/engine/chart-drafts", tags=["chart-plan-drafts"])


def chart_drafts(db=Depends(get_db), adapter=Depends(get_tws_adapter)):
    return ChartPlanDrafts(db, adapter)


@router.get("")
async def list_drafts(db=Depends(get_db)):
    return {"items": await db.chart_plan_drafts()}


@router.post("/size")
async def size_draft(request: ChartDraftSize, drafts=Depends(chart_drafts)):
    try:
        return await drafts.size(request)
    except UNAVAILABLE:
        raise HTTPException(503, detail={"message": "Connect IBKR to verify the stock and calculate size."}) from None
    except ValueError as exc:
        raise HTTPException(422, detail={"message": str(exc)}) from None


@router.put("/{draft_id}")
async def save_draft(draft_id: UUID, request: ChartDraftSave, drafts=Depends(chart_drafts)):
    try:
        return await drafts.save(str(draft_id), request)
    except PlanConflict as exc:
        raise HTTPException(409, detail={"message": str(exc)}) from None
