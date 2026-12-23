"""Published Relative Strength snapshot and rating lookup routes."""

from fastapi import APIRouter, Depends, HTTPException, Request

from deps import get_instrument_identity, get_rs_leaders, require_product_data
from models.rs import (
    RSImportRequest,
    RSLeadersResponse,
    RSLeadersSourceResponse,
    RSRatingRequest,
    RSRatingsResponse,
)
from request_cancellation import ClientDisconnected, run_cancelling_on_disconnect
from services.tws_data import TwsDataService
from services.instrument_identity import InstrumentIdentityService
from services.rs_leaders import RSLeadersService

router = APIRouter(prefix="/rs", tags=["relative-strength"])


@router.post("/leaders/refresh/source", response_model=RSLeadersSourceResponse)
async def refresh_leader_source(
    request: Request,
    _ibkr: TwsDataService = Depends(require_product_data),
    service: RSLeadersService = Depends(get_rs_leaders),
) -> RSLeadersSourceResponse:
    """Validate and persist the public source before checking IBKR identities."""
    try:
        return await run_cancelling_on_disconnect(
            request, service.refresh_source(), label="rs/leaders/refresh/source"
        )
    except ClientDisconnected:
        raise HTTPException(status_code=499, detail="client disconnected")


@router.post("/leaders/refresh/resolve", response_model=RSLeadersResponse)
async def resolve_leaders(
    request: Request,
    _ibkr: TwsDataService = Depends(require_product_data),
    service: RSLeadersService = Depends(get_rs_leaders),
) -> RSLeadersResponse:
    """Resolve saved, validated Fred candidates through the IBKR identity boundary."""
    try:
        return await run_cancelling_on_disconnect(
            request, service.resolve_leaders(), label="rs/leaders/refresh/resolve"
        )
    except ClientDisconnected:
        raise HTTPException(status_code=499, detail="client disconnected")


@router.get("/leaders", response_model=RSLeadersResponse)
async def get_leaders(
    _ibkr: TwsDataService = Depends(require_product_data),
    service: RSLeadersService = Depends(get_rs_leaders),
) -> RSLeadersResponse:
    """Return the last valid local snapshot immediately."""
    return service.get_snapshot()


@router.post("/leaders/refresh", response_model=RSLeadersResponse)
async def refresh_leaders(
    request: Request,
    automatic: bool = False,
    _ibkr: TwsDataService = Depends(require_product_data),
    service: RSLeadersService = Depends(get_rs_leaders),
) -> RSLeadersResponse:
    """Recheck Fred's latest file revision, pin its CSV fetch, and resolve leaders."""
    try:
        return await run_cancelling_on_disconnect(
            request, service.refresh(automatic=automatic), label="rs/leaders/refresh"
        )
    except ClientDisconnected:
        raise HTTPException(status_code=499, detail="client disconnected")


@router.post("/leaders/import", response_model=RSLeadersResponse)
async def import_leaders(
    body: RSImportRequest,
    request: Request,
    _ibkr: TwsDataService = Depends(require_product_data),
    service: RSLeadersService = Depends(get_rs_leaders),
) -> RSLeadersResponse:
    """Validate and resolve RS leaders from a user-imported CSV."""
    try:
        return await run_cancelling_on_disconnect(
            request,
            service.import_csv(body.csv_text, source_label=body.source_label),
            label="rs/leaders/import",
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except ClientDisconnected:
        raise HTTPException(status_code=499, detail="client disconnected")


@router.post("/leaders/compute", response_model=RSLeadersResponse)
async def compute_local_leaders(
    service: RSLeadersService = Depends(get_rs_leaders),
) -> RSLeadersResponse:
    """Compute weighted RS vs SPY across cached local US stock history."""
    try:
        return await service.compute_local()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.post("/ratings", response_model=RSRatingsResponse)
async def get_ratings(
    body: RSRatingRequest,
    request: Request,
    _ibkr: TwsDataService = Depends(require_product_data),
    service: RSLeadersService = Depends(get_rs_leaders),
    identity: InstrumentIdentityService = Depends(get_instrument_identity),
) -> RSRatingsResponse:
    """Look up Fred's published values for known stock conids without changing membership."""
    async def lookup() -> RSRatingsResponse:
        identities = await identity.get_many(body.conids)
        return await service.ratings(identities, body.conids)

    try:
        return await run_cancelling_on_disconnect(request, lookup(), label="rs/ratings")
    except ClientDisconnected:
        raise HTTPException(status_code=499, detail="client disconnected")
