"""FastAPI routes for the top-level Themes workspace."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from deps import get_themes
from models.themes import (
    CustomThemeCreateRequest,
    CustomThemeRecord,
    CustomThemeUpdateRequest,
    ThemeDetailResponse,
    ThemeHoldsResponse,
    ThemesBoardResponse,
    ThemeThresholds,
    TrimEventCreateRequest,
    TrimEventRecord,
)
from request_cancellation import ClientDisconnected, run_cancelling_on_disconnect
from services.themes_service import ThemesService

router = APIRouter(prefix="/themes", tags=["themes"])


async def _guarded(request: Request, coro, label: str):
    try:
        return await run_cancelling_on_disconnect(request, coro, label=label)
    except ClientDisconnected:
        raise HTTPException(status_code=499, detail="client disconnected")


@router.get("/board", response_model=ThemesBoardResponse)
async def get_themes_board(
    request: Request,
    service: ThemesService = Depends(get_themes),
) -> ThemesBoardResponse:
    return await _guarded(request, service.get_board(), "themes/board")


@router.get("/holds", response_model=ThemeHoldsResponse)
async def get_theme_holds(
    request: Request,
    service: ThemesService = Depends(get_themes),
) -> ThemeHoldsResponse:
    return await _guarded(request, service.get_holds(), "themes/holds")


@router.post("/refresh", response_model=ThemesBoardResponse)
async def refresh_themes(
    request: Request,
    theme_id: str | None = None,
    service: ThemesService = Depends(get_themes),
) -> ThemesBoardResponse:
    return await _guarded(request, service.refresh(theme_id=theme_id), "themes/refresh")


@router.get("/{theme_id}", response_model=ThemeDetailResponse)
async def get_theme_detail(
    theme_id: str,
    request: Request,
    service: ThemesService = Depends(get_themes),
) -> ThemeDetailResponse:
    detail = await _guarded(request, service.get_theme_detail(theme_id), "themes/detail")
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Theme '{theme_id}' not found")
    return detail


@router.post("/custom", response_model=CustomThemeRecord)
async def create_custom_theme(
    body: CustomThemeCreateRequest,
    service: ThemesService = Depends(get_themes),
) -> CustomThemeRecord:
    return await service.create_custom_theme(body)


@router.put("/custom/{theme_id}", response_model=CustomThemeRecord)
async def update_custom_theme(
    theme_id: str,
    body: CustomThemeUpdateRequest,
    service: ThemesService = Depends(get_themes),
) -> CustomThemeRecord:
    updated = await service.update_custom_theme(theme_id, body)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Custom theme '{theme_id}' not found")
    return updated


@router.delete("/custom/{theme_id}")
async def delete_custom_theme(
    theme_id: str,
    service: ThemesService = Depends(get_themes),
) -> dict[str, bool]:
    deleted = await service.delete_custom_theme(theme_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Custom theme '{theme_id}' not found")
    return {"deleted": True}


@router.post("/trims", response_model=TrimEventRecord)
async def log_theme_trim(
    body: TrimEventCreateRequest,
    service: ThemesService = Depends(get_themes),
) -> TrimEventRecord:
    return await service.record_trim(body)


@router.put("/thresholds", response_model=ThemeThresholds)
async def update_theme_thresholds(
    body: ThemeThresholds,
    service: ThemesService = Depends(get_themes),
) -> ThemeThresholds:
    return await service.save_thresholds(body)
