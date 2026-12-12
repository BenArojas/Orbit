"""TWS options picker router."""

from fastapi import APIRouter, Depends, HTTPException, Query, status

from deps import require_product_data
from models.option_comparison import OptionComparisonLevels, OptionComparisonRequest, OptionComparisonResult
from models.option_picker import (
    OptionChainResponse,
    OptionExpirationsResponse,
    SingleOptionStrikeResponse,
)
from models.options_copilot import (
    MiniOptionChainResponse,
    OptionIntentRequest,
    OptionIntentResponse,
)
from services.tws_data import TwsDataService
from services.options import OptionLookupError, OptionService
from services.option_comparison import OptionComparisonService
from services.options_copilot import OptionsCopilotService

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


@router.get("/mini-chain/{underlying_conid}", response_model=MiniOptionChainResponse)
async def option_mini_chain(
    underlying_conid: int,
    expiration: str = Query(..., min_length=1),
    strikes_around_atm: int = Query(default=5, ge=1, le=10),
    ibkr: TwsDataService = Depends(require_product_data),
) -> MiniOptionChainResponse:
    try:
        return await OptionsCopilotService(ibkr).mini_chain(
            underlying_conid, expiration, strikes_around_atm=strikes_around_atm
        )
    except OptionLookupError as exc:
        raise _lookup_error(exc) from exc


@router.post("/copilot/propose", response_model=OptionIntentResponse)
async def propose_option_intent(
    request: OptionIntentRequest,
    ibkr: TwsDataService = Depends(require_product_data),
) -> OptionIntentResponse:
    try:
        return await OptionsCopilotService(ibkr).propose(request)
    except OptionLookupError as exc:
        raise _lookup_error(exc) from exc


@router.post("/copilot/compare", response_model=OptionComparisonResult)
async def compare_options(
    request: OptionComparisonRequest,
    ibkr: TwsDataService = Depends(require_product_data),
) -> OptionComparisonResult:
    return await OptionComparisonService(ibkr).compare_options(request)


@router.get("/copilot/levels", response_model=OptionComparisonLevels)
async def comparison_levels(
    symbol: str = Query(..., min_length=1, max_length=12, pattern=r"^[A-Za-z0-9.\-]+$"),
    ibkr: TwsDataService = Depends(require_product_data),
) -> OptionComparisonLevels:
    symbol = symbol.upper()
    conid = await ibkr.get_conid(symbol)
    return OptionComparisonLevels(symbol=symbol, underlying_conid=conid, levels=await OptionsCopilotService(ibkr)._chart_levels(conid))
