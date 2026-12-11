from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from deps import get_db, get_tws_adapter
from models.chart_plan_draft import ChartDraftSave, ChartDraftSize
from services.chart_plan_drafts import UNAVAILABLE, ChartPlanDrafts
from services.plan_store import ChartDraftNotFound, PlanConflict

router = APIRouter(prefix="/engine/chart-drafts", tags=["chart-plan-drafts"])


def chart_drafts(db=Depends(get_db), adapter=Depends(get_tws_adapter)):
    return ChartPlanDrafts(db, adapter)


@router.get("")
async def list_drafts(db=Depends(get_db)):
    return {"items": await db.chart_plan_drafts()}


@router.delete("/{draft_id}", status_code=204)
async def discard_draft(draft_id: UUID, revision: Annotated[int, Query(ge=1)], db=Depends(get_db)) -> None:
    try:
        await db.discard_chart_plan_draft(str(draft_id), revision)
    except ChartDraftNotFound as exc:
        raise HTTPException(404, detail={"message": str(exc)}) from None
    except PlanConflict as exc:
        raise HTTPException(409, detail={"message": str(exc)}) from None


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
