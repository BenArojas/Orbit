"""Earnings, dividend, and news catalyst routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from deps import get_catalysts
from models.catalysts import CatalystBatchRequest, CatalystBatchResponse, CatalystSnapshot
from services.catalyst_service import CatalystService

router = APIRouter(prefix="/engine/catalysts", tags=["catalysts"])


@router.get("/{conid}", response_model=CatalystSnapshot)
async def get_catalyst(
    conid: int,
    symbol: str | None = None,
    service: CatalystService = Depends(get_catalysts),
) -> CatalystSnapshot:
    if conid <= 0:
        raise HTTPException(422, detail="A valid stock contract ID is required.")
    return await service.get_catalyst(conid, symbol=symbol)


@router.post("/batch", response_model=CatalystBatchResponse)
async def get_catalysts_batch(
    request: CatalystBatchRequest,
    service: CatalystService = Depends(get_catalysts),
) -> CatalystBatchResponse:
    items = await service.get_batch([(item.conid, item.symbol) for item in request.items])
    return CatalystBatchResponse(items=items)
