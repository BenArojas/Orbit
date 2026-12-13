"""Whole-market live IBKR scanner routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from deps import get_db, get_market_assessment, get_product_data, get_rs_leaders, get_tws_adapter
from models.discovery import EvidenceBatch, EvidenceRequest, PriceBatch
from models.market_scanner import (
    BoardRequest,
    BoardSnapshot,
    ScannerPresetMeta,
    ScannerRunRequest,
    ScannerRunResponse,
)
from services.tws_market_scanner import list_scanner_presets

router = APIRouter(prefix="/scanner", tags=["scanner"])


@router.get("/presets", response_model=list[ScannerPresetMeta])
async def get_scanner_presets() -> list[ScannerPresetMeta]:
    return list_scanner_presets()


@router.post("/board", response_model=BoardSnapshot)
async def scanner_board(
    request: BoardRequest,
    adapter=Depends(get_tws_adapter),
) -> BoardSnapshot:
    return await adapter._market_scanner.board(request)


@router.post("/evidence", response_model=EvidenceBatch)
async def scanner_evidence(
    request: EvidenceRequest,
    adapter=Depends(get_tws_adapter),
    data=Depends(get_product_data),
    rs=Depends(get_rs_leaders),
    assessment=Depends(get_market_assessment),
    db=Depends(get_db),
) -> EvidenceBatch:
    return await adapter._discovery_evidence.evaluate(
        request,
        data=data,
        rs=rs,
        assessment=assessment,
        db=db,
    )


@router.get("/prices", response_model=PriceBatch)
async def scanner_prices(
    conids: str = Query(min_length=1, max_length=120),
    connection_id: str | None = Query(default=None, max_length=128),
    adapter=Depends(get_tws_adapter),
) -> PriceBatch:
    try:
        parsed = [int(part.strip()) for part in conids.split(",") if part.strip()]
    except ValueError:
        raise HTTPException(status_code=422, detail="conids must be comma-separated positive integers.") from None
    if not parsed or len(parsed) > 6 or any(c <= 0 for c in parsed):
        raise HTTPException(status_code=422, detail="Provide 1 to 6 positive conids.")
    unique = list(dict.fromkeys(parsed))
    return adapter._discovery_evidence.prices(unique, connection_id)


@router.post("/run", response_model=ScannerRunResponse)
async def run_scanner_preset(
    request: ScannerRunRequest,
    adapter=Depends(get_tws_adapter),
) -> ScannerRunResponse:
    return await adapter._market_scanner.run_preset(
        request.preset_id,
        request.filters,
        force_refresh=request.force_refresh,
    )
