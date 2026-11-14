"""Authenticated Phase 2 engine API. No order submission endpoint."""
import asyncio
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

from deps import get_db, get_tws_adapter, get_product_data, get_rs_leaders, get_market_assessment
from models.plan_engine import GuardSettings, PlanDraft, PlanRevision, PlanSelection, PlaybookSettings
from services.plan_engine import PlanEngine
from services.plan_store import PlanConflict
from services.tws_broker_adapter import TwsPlaceOrderGuardError
from services.plan_analysis import completed_bars, indicator_evidence, compare, playbook_evidence, session_bars

router = APIRouter(prefix="/engine", tags=["plan-engine"])


def engine(db=Depends(get_db), adapter=Depends(get_tws_adapter)):
    return PlanEngine(db, adapter)


@router.post("/plans")
async def create(draft: PlanDraft, service=Depends(engine)):
    return await service.db.save_engine_plan(draft.model_dump(mode="json"))


@router.get("/plans")
async def plans(service=Depends(engine)):
    return {"items": await service.db.engine_plans()}


@router.get("/plans/{plan_id}")
async def plan(plan_id: str, service=Depends(engine)):
    try:
        return {**await service.plan(plan_id), "revisions": await service.db.engine_revisions(plan_id)}
    except KeyError:
        raise HTTPException(404, "Plan not found") from None


@router.post("/plans/{plan_id}/revisions")
async def revise(plan_id: str, revision: PlanRevision, service=Depends(engine)):
    try:
        return await service.db.save_engine_plan(revision.draft.model_dump(mode="json"), plan_id=plan_id, based_on=revision.based_on)
    except PlanConflict as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/plans/{plan_id}/preview")
async def preview(plan_id: str, selection: PlanSelection, service=Depends(engine)):
    try:
        return await service.preview(plan_id, selection.revision)
    except PlanConflict as exc:
        raise HTTPException(409, str(exc)) from None
    except KeyError:
        raise HTTPException(404, "Plan not found") from None
    except TwsPlaceOrderGuardError as exc:
        raise HTTPException(409, detail={"code": exc.error_code, "message": "A verified paper connection is required."}) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.get("/state")
async def state(service=Depends(engine)):
    return await service.reconcile()


@router.get("/guardrails")
async def guardrails(service=Depends(engine)):
    return await service.settings()


@router.put("/guardrails")
async def save_guardrails(settings: GuardSettings, service=Depends(engine)):
    await service.db.set_setting("orbit.engine.guardrails", settings.model_dump_json())
    return settings


@router.get("/playbooks")
async def playbooks(service=Depends(engine)):
    raw = await service.db.get_setting("orbit.engine.playbooks")
    return PlaybookSettings.model_validate_json(raw) if raw else PlaybookSettings()


@router.put("/playbooks")
async def save_playbooks(settings: PlaybookSettings, service=Depends(engine)):
    await service.db.set_setting("orbit.engine.playbooks", settings.model_dump_json())
    return settings


@router.get("/analysis/{conid}")
async def analysis(conid: int, data=Depends(get_product_data), rs=Depends(get_rs_leaders),
                   assessment=Depends(get_market_assessment), db=Depends(get_db)):
    now = datetime.now(timezone.utc)
    daily_history, weekly_history, intraday_history, posture = await asyncio.gather(
        data.history(conid, "3y", "1d"), data.history(conid, "3y", "1w"), data.history(conid, "2d", "5min"), assessment.get_assessment())
    daily, weekly = completed_bars(daily_history, now), completed_bars(weekly_history, now, weekly=True)
    intraday = session_bars(intraday_history, now)
    indicators = indicator_evidence(daily, weekly, intraday)
    raw = await db.get_setting("orbit.engine.playbooks")
    settings = PlaybookSettings.model_validate_json(raw) if raw else PlaybookSettings()
    quote = await data.adapter.get_quote(conid)
    spread = quote.ask - quote.bid if quote.entry_data_eligible and quote.ask is not None and quote.bid is not None else None
    snapshot = rs.get_snapshot()
    rating = next((item.published_percentile for item in snapshot.items if item.conid == conid), None) if snapshot.status == "available" else None
    return {"conid": conid, "source": "tws", "completed_bars_only": True, "indicators": indicators,
            "coverage": {"daily": len(daily), "weekly": len(weekly), "rs": "top_30_only"},
            "playbooks": playbook_evidence(daily, weekly, indicators, posture=posture.posture, rating=rating,
                                           ath_verified=daily_history["coverage"]["ath_status"] == "verified",
                                           params=settings.model_dump(), intraday=intraday, spread=spread)}


@router.get("/compare/{conid}")
async def comparison(conid: int, peers: list[int] = Query(default=[], max_length=3), data=Depends(get_product_data)):
    now = datetime.now(timezone.utc)
    metadata = await data.contract_info(conid)
    stock = completed_bars(await data.history(conid, "2y", "1d"), now)
    market_id = await data.get_conid("SPY", sec_type="STK")
    sector = metadata.get("sector_etf")
    sector_id = await data.get_conid(sector, sec_type="STK") if sector else None
    ids = {market_id, *peers, *([sector_id] if sector_id else [])}
    histories = await asyncio.gather(*(data.history(cid, "2y", "1d") for cid in sorted(ids)))
    results = {cid: compare(stock, completed_bars(history, now)) for cid, history in zip(sorted(ids), histories)}
    return {"conid": conid, "market": results[market_id],
            "sector": results[sector_id] if sector_id else {"status": "unavailable", "reason": "Unknown sector mapping"},
            "peers": [{"conid": cid, **results[cid]} for cid in peers]}
