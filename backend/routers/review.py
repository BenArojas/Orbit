"""Trusted desktop journal API."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response

from deps import get_db
from models.review import ReviewSnapshot, TradeJournal, TradeJournalUpdate, TradeReplayResponse
from services.review import (
    build_review,
    build_trade_replay_for_plan,
    export_review_ledger,
    save_trade_journal,
)

router = APIRouter(prefix="/engine", tags=["review"])


def _optional_adapter(request: Request):
    return getattr(request.app.state, "tws_adapter", None)


@router.get("/review", response_model=ReviewSnapshot)
async def review(request: Request, db=Depends(get_db)) -> ReviewSnapshot:
    return await build_review(db, adapter=_optional_adapter(request))


@router.put("/review/trades/{plan_id}/journal", response_model=TradeJournal)
async def update_trade_journal(
    plan_id: str,
    body: TradeJournalUpdate,
    request: Request,
    db=Depends(get_db),
) -> TradeJournal:
    saved = await save_trade_journal(
        db, plan_id, tags=list(body.tags), notes=body.notes, market_posture=body.market_posture,
        adapter=_optional_adapter(request),
    )
    if saved is None:
        raise HTTPException(status_code=404, detail={"message": "Trade plan not found."})
    return saved


@router.get("/review/trades/{plan_id}/replay", response_model=TradeReplayResponse)
async def trade_replay(plan_id: str, request: Request, db=Depends(get_db)) -> TradeReplayResponse:
    replay = await build_trade_replay_for_plan(db, plan_id, adapter=_optional_adapter(request))
    if replay is None:
        raise HTTPException(status_code=404, detail={"message": "Trade replay not found."})
    return replay


@router.get("/review/export")
async def export_review(
    request: Request,
    format: Literal["csv", "json"] = Query(default="csv"),
    db=Depends(get_db),
) -> Response:
    body, media_type, filename = await export_review_ledger(db, format, adapter=_optional_adapter(request))
    return Response(
        content=body,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
