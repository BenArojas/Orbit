"""Portfolio Risk, Exposure, and Correlation Lens routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from deps import get_db, get_product_data, get_tws_adapter
from models.portfolio_risk import PlanCorrelationResponse, PortfolioRiskResponse
from services.portfolio_risk import build_plan_correlation_warning, build_portfolio_risk_snapshot

router = APIRouter(prefix="/engine/portfolio", tags=["portfolio-risk"])


@router.get("/risk", response_model=PortfolioRiskResponse)
async def portfolio_risk(
    include_matrix: bool = Query(default=False),
    sector_threshold_pct: float = Query(default=30.0, ge=5.0, le=100.0),
    adapter=Depends(get_tws_adapter),
    db=Depends(get_db),
    data=Depends(get_product_data),
) -> PortfolioRiskResponse:
    result = await build_portfolio_risk_snapshot(
        adapter,
        db,
        data,
        include_matrix=include_matrix,
        sector_threshold_pct=sector_threshold_pct,
    )
    return PortfolioRiskResponse.model_validate(result)


@router.get("/correlation/{conid}", response_model=PlanCorrelationResponse)
async def plan_correlation(
    conid: int,
    threshold: float = Query(default=0.75, ge=0.1, le=0.99),
    direction: str = Query(default="long", pattern="^(long|short)$"),
    adapter=Depends(get_tws_adapter),
    db=Depends(get_db),
    data=Depends(get_product_data),
) -> PlanCorrelationResponse:
    if conid <= 0:
        raise HTTPException(422, detail="A valid stock contract ID is required.")
    result = await build_plan_correlation_warning(
        adapter,
        db,
        conid,
        data,
        threshold=threshold,
        direction=direction,
    )
    return PlanCorrelationResponse.model_validate(result)
