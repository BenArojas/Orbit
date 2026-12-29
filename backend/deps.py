"""
FastAPI dependency injection helpers.
Pulls singleton services from app.state so routers stay thin.

Each service is created once during app startup (in main.py lifespan)
and stashed on app.state. These helpers let any router grab them
without knowing how they were created.
"""

from fastapi import Depends, HTTPException, Request

from services.tws_broker_adapter import TwsBrokerAdapter
from services.db import DatabaseService
from services.sectors import SectorService
from services.market_assessment import MarketAssessmentService
from services.instrument_identity import InstrumentIdentityService
from services.scanner import ScannerService
from services.rs_leaders import RSLeadersService
from services.themes_service import ThemesService


def get_product_data(request: Request):
    return request.app.state.product_data


async def require_product_data(data=Depends(get_product_data)):
    if not data.state.authenticated:
        raise HTTPException(status_code=503, detail={
            "error": "tws_disconnected", "message": "Connect to TWS / IB Gateway first.",
        })
    return data


def get_db(request: Request) -> DatabaseService:
    """Get the database service singleton stashed on app.state during lifespan."""
    return request.app.state.db


def get_instrument_identity(
    db: DatabaseService = Depends(get_db),
) -> InstrumentIdentityService:
    """Get an instrument identity service for the active database dependency."""
    return InstrumentIdentityService(db)


def get_sectors(request: Request) -> SectorService:
    """Get the sector service singleton stashed on app.state during lifespan."""
    return request.app.state.sectors


def get_market_assessment(request: Request) -> MarketAssessmentService:
    """Get the Parallax completed-session assessment service."""
    return request.app.state.market_assessment


def get_rs_leaders(request: Request) -> RSLeadersService:
    """Get the published Parallax RS snapshot service."""
    return request.app.state.rs_leaders


def get_scanner(request: Request) -> ScannerService:
    """Get the background scanner singleton stashed on app.state during lifespan."""
    return request.app.state.scanner


def get_tws_adapter(request: Request) -> TwsBrokerAdapter:
    """Get the TWS broker adapter singleton stashed on app.state during lifespan."""
    return request.app.state.tws_adapter


def get_catalysts(request: Request):
    """Get the catalyst service singleton stashed on app.state during lifespan."""
    return request.app.state.catalysts


def get_themes(request: Request) -> ThemesService:
    """Get the Themes leadership service singleton stashed on app.state."""
    return request.app.state.themes
