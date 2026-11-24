from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError

from deps import get_db
from exceptions import IBKRError
from models.agent_thesis import ScreenshotCheck, ScreenshotInput, ThesisAcceptance, ThesisInput, ThesisProposal
from services.agent_screenshot import inspect_screenshot
from services.agent_thesis_plans import propose
from services.plan_engine import PlanEngine

router = APIRouter(prefix="/agent/thesis", tags=["agent"])


@router.post("/inspect")
async def inspect(request: Request) -> ScreenshotCheck:
    try:
        value = ScreenshotInput.model_validate(await request.json())
    except (ValidationError, ValueError):
        raise HTTPException(422, detail={"message": "Choose a ticker and a PNG or JPEG under 3 MB."}) from None
    return await inspect_screenshot(request.app.state, value)


@router.post("/propose")
async def build(value: ThesisInput, request: Request, db=Depends(get_db)) -> ThesisProposal:
    state = request.app.state
    try:
        result = await propose(state.agent_market, PlanEngine(db, state.tws_adapter), value)
    except (IBKRError, TimeoutError):
        raise HTTPException(503, detail={"message": "Market data unavailable. Manual Plans still work."}) from None
    except ValueError as exc:
        raise HTTPException(422, detail={"message": str(exc)}) from None
    return state.agent_proposals.keep(result)


@router.post("/accept")
async def accept(value: ThesisAcceptance, request: Request, db=Depends(get_db)):
    try:
        return {"items": await request.app.state.agent_proposals.accept(db, value.proposal_id)}
    except ValueError as exc:
        raise HTTPException(409, detail={"message": str(exc)}) from None
