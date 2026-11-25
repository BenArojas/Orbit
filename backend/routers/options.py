"""TWS options picker router."""

from fastapi import APIRouter, Depends, HTTPException, Query, status

from deps import require_product_data
from models.option_picker import (
    OptionChainResponse,
    OptionExpirationsResponse,
    SingleOptionStrikeResponse,
)
from services.tws_data import TwsDataService
from services.options import OptionLookupError, OptionService

router = APIRouter(prefix="/data/options", tags=["options"])


def _service(ibkr: TwsDataService) -> OptionService:
    return OptionService(ibkr)


def _lookup_error(exc: OptionLookupError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={"error": "option_lookup_failed", "message": str(exc)},
    )


@router.get("/expirations/{underlying_conid}", response_model=OptionExpirationsResponse)
async def option_expirations(
    underlying_conid: int,
    symbol: str = Query(..., min_length=1),
    ibkr: TwsDataService = Depends(require_product_data),
) -> OptionExpirationsResponse:
    try:
        expirations = await _service(ibkr).expirations(underlying_conid, symbol)
    except OptionLookupError as exc:
        raise _lookup_error(exc) from exc
    return OptionExpirationsResponse(
        underlying_conid=underlying_conid,
        symbol=symbol.upper(),
        expirations=expirations,
    )


@router.get("/chain/{underlying_conid}", response_model=OptionChainResponse)
async def option_chain(
    underlying_conid: int,
    expiration: str = Query(..., min_length=1),
    ibkr: TwsDataService = Depends(require_product_data),
) -> OptionChainResponse:
    strikes = await _service(ibkr).strikes(underlying_conid, expiration)
    return OptionChainResponse(
        underlying_conid=underlying_conid,
        expiration=expiration,
        all_strikes=strikes,
        chain={},
    )


@router.get("/contract/{underlying_conid}", response_model=SingleOptionStrikeResponse)
async def option_contract(
    underlying_conid: int,
    expiration: str = Query(..., min_length=1),
    strike: float = Query(..., gt=0),
    ibkr: TwsDataService = Depends(require_product_data),
) -> SingleOptionStrikeResponse:
    pair = await _service(ibkr).contract_pair(underlying_conid, expiration, strike)
    return SingleOptionStrikeResponse(strike=strike, data=pair)
