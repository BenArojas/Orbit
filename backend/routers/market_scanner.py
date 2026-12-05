"""Whole-market live IBKR scanner routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from deps import get_tws_adapter
from models.market_scanner import ScannerPresetMeta, ScannerRunRequest, ScannerRunResponse
from services.tws_market_scanner import list_scanner_presets

router = APIRouter(prefix="/scanner", tags=["scanner"])


@router.get("/presets", response_model=list[ScannerPresetMeta])
async def get_scanner_presets() -> list[ScannerPresetMeta]:
    return list_scanner_presets()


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
