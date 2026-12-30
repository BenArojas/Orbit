"""Authenticated plan engine API, including Phase 5 human-confirmed paper submission."""
import asyncio
from contextlib import aclosing
from datetime import datetime, timezone
from time import monotonic_ns

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
import json

from deps import get_db, get_tws_adapter, get_product_data, get_rs_leaders, get_market_assessment
from models.chart_timeframe import ChartTimeframe
from models.option_management import (
    CancelOptionExit, ConfirmedOptionExit, OptionExitPreview, OptionExitRequest, OptionExitResult, OptionExitStatus,
)
from models.plan_engine import (
    AdoptHoldingRequest, BatchAnalysisRequest, ForkChoiceRequest, GuardSettings, PartialTrimRequest,
    PlanCancelRequest, PlanDraft, PlanRevision, PlanSelection, PlanSubmission, PlaybookPresetCreate,
    PlaybookPresetResponse, PlaybookPresetUpdate, PlaybookSettings,
    ProtectHoldingRequest, RiskProposal, RiskAcceptance, TightenStopRequest, TrailingStopRequest,
    WidenPreviewRequest, WidenStopRequest, WorkingOrderCancelRequest,
)
from services.plan_engine import PlanEngine
from services.option_management import OptionManagementService
from services.latency_trace import latency_enabled
from services.plan_errors import PlanBlockedError, PlanSubmissionInterruptedError
from services.plan_live import LiveTradeService
from services.plan_store import PlanConflict
from services.plan_watch import watch_plan
from services.tws_errors import TwsPlaceOrderGuardError
from services.plan_analysis import assemble_analysis, completed_bars, compare, session_bars
from services.ideas_chart import chart_evidence, comparison_snapshot, history_or_empty
from services.ideas_chart_live import LIVE_CHART_TIMEFRAMES, chart_updates
from exceptions import IBKRConnectionError, IBKRError, SymbolNotFoundError

router = APIRouter(prefix="/engine", tags=["plan-engine"])


@router.get("/latency/clock", include_in_schema=False)
async def latency_clock():
    if not latency_enabled():
        raise HTTPException(404)
    return {"monotonic_ms": monotonic_ns() / 1e6}


def engine(db=Depends(get_db), adapter=Depends(get_tws_adapter)):
    return PlanEngine(db, adapter)


def live_service(request: Request, service=Depends(engine)):
    data = None
    if hasattr(request.app.state, "tws_data"):
        data = request.app.state.tws_data
    elif hasattr(request.app.state, "tws_adapter") and hasattr(request.app.state, "db"):
        from services.tws_data import TwsDataService
        data = TwsDataService(request.app.state.tws_adapter, request.app.state.db)
    return LiveTradeService(service.db, service.adapter, service, data=data)


@router.post("/size")
async def size(draft: PlanDraft, service=Depends(engine)):
    try:
        return await service.size_draft(draft)
    except TwsPlaceOrderGuardError as exc:
        raise HTTPException(409, detail={"code": exc.error_code, "message": "Reconnect the verified paper Gateway."}) from None
    except ValueError as exc:
        raise HTTPException(422, detail={"message": str(exc)}) from None
    except (IBKRError, RuntimeError, TimeoutError):
        raise HTTPException(503, detail={"message": "Contract data unavailable. Reconnect Gateway and retry."}) from None


@router.post("/plans")
async def create(draft: PlanDraft, service=Depends(engine)):
    return await service.db.save_engine_plan(draft.model_dump(mode="json"), now=service.now())


@router.get("/plans")
async def plans(service=Depends(engine)):
    items = await service.db.engine_plans()
    statuses = await service.plan_order_statuses(items)
    return {"items": [{**item, "order_state": statuses[item["id"]]} for item in items]}


@router.get("/plans/{plan_id}")
async def plan(plan_id: str, service=Depends(engine)):
    try:
        return {
            **await service.plan(plan_id),
            "revisions": await service.db.engine_revisions(plan_id),
            "order_state": await service.plan_order_status(plan_id),
        }
    except KeyError:
        raise HTTPException(404, "Plan not found") from None


@router.get("/plans/{plan_id}/order-status")
async def order_status(plan_id: str, refresh: bool = True, service=Depends(engine)):
    try:
        return await service.plan_order_status(plan_id, refresh=refresh)
    except KeyError:
        raise HTTPException(404, detail={"message": "Plan not found"}) from None
    except (IBKRError, RuntimeError, TimeoutError):
        return await service.plan_order_status(plan_id, refresh=False)


@router.post("/risk-preview")
async def risk_preview(request: RiskProposal, service=Depends(engine)):
    return await risk_change(service.risk_proposal, request)


@router.post("/risk-revisions")
async def risk_revisions(request: RiskAcceptance, service=Depends(engine)):
    return await risk_change(service.accept_risk, request)


async def risk_change(operation, request):
    try:
        return await operation(request)
    except PlanConflict as exc:
        raise HTTPException(409, detail={"message": str(exc)}) from None
    except KeyError:
        raise HTTPException(404, detail={"message": "Plan not found"}) from None
    except ValueError as exc:
        raise HTTPException(422, detail={"message": str(exc)}) from None
    except (IBKRError, TwsPlaceOrderGuardError, RuntimeError, TimeoutError):
        raise HTTPException(503, detail={"message": "Sizing unavailable. No risk revisions were saved."}) from None


@router.get("/plans/{plan_id}/watch-status")
async def watch_status(plan_id: str, service=Depends(engine)):
    try:
        return await service.watch_status(plan_id)
    except PlanConflict as exc:
        raise HTTPException(409, detail={"message": str(exc)}) from None
    except KeyError:
        raise HTTPException(404, detail={"message": "Plan not found"}) from None
    except (IBKRError, TwsPlaceOrderGuardError, RuntimeError, TimeoutError):
        raise HTTPException(503, detail={"message": "Watch price unavailable. Reconnect Gateway; no order was sent."}) from None


async def _watch_lines(service, plan_id: str, revision: int):
    try:
        async with aclosing(service.watch_updates(plan_id, revision)) as updates:
            async for update in updates:
                yield json.dumps(jsonable_encoder(update), separators=(",", ":")) + "\n"
    except (PlanConflict, KeyError, IBKRError, RuntimeError, TimeoutError, OSError):
        return


@router.get("/plans/{plan_id}/watch-stream")
async def watch_stream(plan_id: str, revision: int = Query(ge=1), service=Depends(engine)):
    try:
        await watch_plan(service, plan_id, revision)
    except PlanConflict as exc:
        raise HTTPException(409, detail={"message": str(exc)}) from None
    except KeyError:
        raise HTTPException(404, detail={"message": "Plan not found"}) from None
    return StreamingResponse(_watch_lines(service, plan_id, revision),
                             media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})


@router.post("/plans/{plan_id}/revisions")
async def revise(plan_id: str, revision: PlanRevision, service=Depends(engine)):
    try:
        return await service.db.save_engine_plan(revision.draft.model_dump(mode="json"), plan_id=plan_id, based_on=revision.based_on, now=service.now())
    except PlanConflict as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/plans/{plan_id}/prewarm")
async def prewarm(plan_id: str, selection: PlanSelection, service=Depends(engine)):
    try:
        return await service.prewarm(plan_id, selection.revision)
    except PlanConflict as exc:
        raise HTTPException(409, str(exc)) from None
    except KeyError:
        raise HTTPException(404, "Plan not found") from None
    except TwsPlaceOrderGuardError as exc:
        raise HTTPException(409, detail={"code": exc.error_code, "message": "A verified paper connection is required."}) from None
    except (IBKRError, RuntimeError, TimeoutError):
        raise HTTPException(503, detail={"message": "Prewarm unavailable."}) from None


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
    except (IBKRError, RuntimeError, TimeoutError):
        raise HTTPException(503, detail={"message": "Preflight unavailable. Reconnect Gateway and retry; nothing was sent."}) from None


@router.post("/plans/{plan_id}/submit")
async def submit(plan_id: str, submission: PlanSubmission, service=Depends(engine)):
    try:
        return await service.submit(plan_id, submission.revision, submission.idempotency_key)
    except PlanBlockedError as exc:
        raise HTTPException(
            409,
            detail={
                "code": "guardrail_blocked",
                "blocks": exc.blocks,
                "message": "Send-time checks blocked submission. Nothing was sent to the broker.",
            },
        ) from None
    except PlanConflict as exc:
        raise HTTPException(409, detail={"code": "plan_conflict", "message": str(exc)}) from None
    except KeyError:
        raise HTTPException(404, detail={"message": "Plan not found"}) from None
    except TwsPlaceOrderGuardError as exc:
        raise HTTPException(
            409,
            detail={"code": exc.error_code, "message": "A verified paper connection is required. Nothing was sent."},
        ) from None
    except ValueError as exc:
        raise HTTPException(422, detail={"message": str(exc)}) from None
    except PlanSubmissionInterruptedError as exc:
        raise HTTPException(
            503,
            detail={"code": "submission_interrupted", "message": str(exc), "order_state": exc.order_state},
        ) from None
    except (IBKRError, RuntimeError, TimeoutError):
        raise HTTPException(
            503,
            detail={"code": "broker_unavailable", "message": "Gateway unavailable before submission; check status after reconnecting."},
        ) from None


@router.post("/plans/{plan_id}/cancel-entry")
async def cancel_entry(plan_id: str, request: PlanCancelRequest | None = None, service=Depends(engine)):
    try:
        return await service.cancel_armed_entry(plan_id, reason=(request.reason if request else "owner_cancel"))
    except KeyError:
        raise HTTPException(404, detail={"message": "Plan not found"}) from None
    except PlanConflict as exc:
        raise HTTPException(409, detail={"code": "no_open_entry", "message": str(exc)}) from None
    except TwsPlaceOrderGuardError as exc:
        raise HTTPException(409, detail={"code": exc.error_code, "message": "A verified paper connection is required to cancel."}) from None
    except (IBKRConnectionError, IBKRError, RuntimeError, TimeoutError) as exc:
        raise HTTPException(
            503,
            detail={
                "code": "gateway_disconnected",
                "message": str(exc) or "Gateway is disconnected. Submitted orders remain at IBKR until Orbit reconnects.",
            },
        ) from None


@router.post("/guardrails/check-armed")
async def check_armed_guardrails(service=Depends(engine)):
    try:
        return await service.enforce_armed_guardrails()
    except TwsPlaceOrderGuardError as exc:
        raise HTTPException(409, detail={"code": exc.error_code, "message": "A verified paper connection is required."}) from None
    except (IBKRError, RuntimeError, TimeoutError):
        raise HTTPException(503, detail={"message": "Unable to verify armed orders right now."}) from None


@router.get("/state")
async def state(service=Depends(engine)):
    return await service.reconcile()


@router.get("/guardrails")
async def guardrails(service=Depends(engine)):
    return await service.settings()


@router.put("/guardrails")
async def save_guardrails(settings: GuardSettings, service=Depends(engine)):
    await service.db.set_setting("orbit.engine.guardrails", settings.model_dump_json())
    try:
        await service.enforce_armed_guardrails()
    except (TwsPlaceOrderGuardError, IBKRError, RuntimeError, TimeoutError):
        pass
    return settings


@router.get("/playbooks")
async def playbooks(service=Depends(engine)):
    raw = await service.db.get_setting("orbit.engine.playbooks")
    return PlaybookSettings.model_validate_json(raw) if raw else PlaybookSettings()


@router.put("/playbooks")
async def save_playbooks(settings: PlaybookSettings, service=Depends(engine)):
    await service.db.set_setting("orbit.engine.playbooks", settings.model_dump_json())
    return settings


@router.get("/playbooks/presets", response_model=list[PlaybookPresetResponse])
async def list_playbook_presets(db=Depends(get_db)):
    return await db.list_playbook_presets()


@router.post("/playbooks/presets", response_model=PlaybookPresetResponse, status_code=201)
async def create_playbook_preset(body: PlaybookPresetCreate, db=Depends(get_db)):
    try:
        return await db.create_playbook_preset(
            name=body.name,
            description=body.description,
            settings=body.settings.model_dump(),
        )
    except ValueError as exc:
        raise HTTPException(409, detail={"message": str(exc)}) from None


@router.put("/playbooks/presets/{preset_id}", response_model=PlaybookPresetResponse)
async def update_playbook_preset(preset_id: str, body: PlaybookPresetUpdate, db=Depends(get_db)):
    try:
        updated = await db.update_playbook_preset(
            preset_id,
            name=body.name,
            description=body.description,
            settings=body.settings.model_dump() if body.settings is not None else None,
        )
    except ValueError as exc:
        raise HTTPException(409, detail={"message": str(exc)}) from None
    if updated is None:
        raise HTTPException(404, detail={"message": "Playbook preset not found"})
    return updated


@router.post("/playbooks/presets/{preset_id}/activate", response_model=PlaybookSettings)
async def activate_playbook_preset(preset_id: str, db=Depends(get_db)):
    preset = await db.get_playbook_preset(preset_id)
    if preset is None:
        raise HTTPException(404, detail={"message": "Playbook preset not found"})
    settings = PlaybookSettings.model_validate(preset["settings"])
    await db.set_setting("orbit.engine.playbooks", settings.model_dump_json())
    return settings


@router.delete("/playbooks/presets/{preset_id}", status_code=204)
async def delete_playbook_preset(preset_id: str, db=Depends(get_db)):
    if not await db.delete_playbook_preset(preset_id):
        raise HTTPException(404, detail={"message": "Playbook preset not found"})


async def _evaluate_analysis(conid: int, data, rs, settings, posture, now, catalyst_svc=None):
    daily_history, weekly_history, intraday_history = await asyncio.gather(
        history_or_empty(data, conid, "3y", "1d", include_earliest=True),
        history_or_empty(data, conid, "3y", "1w", include_earliest=False),
        history_or_empty(data, conid, "2d", "5min", include_earliest=False),
    )
    daily, weekly = completed_bars(daily_history, now), completed_bars(weekly_history, now, weekly=True)
    intraday = session_bars(intraday_history, now)
    try:
        quote = await data.adapter.get_quote(conid)
    except (IBKRError, RuntimeError, TimeoutError):
        quote = None
    spread = quote.ask - quote.bid if quote and quote.entry_data_eligible and quote.ask is not None and quote.bid is not None else None
    catalyst = None
    if catalyst_svc is not None:
        try:
            catalyst = await catalyst_svc.get_catalyst(conid)
        except Exception:
            catalyst = None
    snapshot = rs.get_snapshot()
    rating = next((item.published_percentile for item in snapshot.items if item.conid == conid), None) if snapshot.status == "available" else None
    return assemble_analysis(
        conid,
        daily,
        weekly,
        intraday,
        ath_status=daily_history.get("coverage", {}).get("ath_status", "unknown"),
        posture=posture.posture,
        rating=rating,
        params=settings.model_dump(),
        spread=spread,
        catalyst=catalyst,
    )


@router.get("/analysis/{conid}")
async def analysis(conid: int, request: Request, data=Depends(get_product_data), rs=Depends(get_rs_leaders),
                   assessment=Depends(get_market_assessment), db=Depends(get_db)):
    now = datetime.now(timezone.utc)
    raw, posture = await asyncio.gather(db.get_setting("orbit.engine.playbooks"), assessment.get_assessment())
    settings = PlaybookSettings.model_validate_json(raw) if raw else PlaybookSettings()
    catalyst_svc = getattr(request.app.state, "catalysts", None)
    return await _evaluate_analysis(conid, data, rs, settings, posture, now, catalyst_svc=catalyst_svc)


@router.post("/analysis/batch")
async def analysis_batch(request_body: BatchAnalysisRequest, request: Request, data=Depends(get_product_data),
                         rs=Depends(get_rs_leaders), assessment=Depends(get_market_assessment),
                         db=Depends(get_db)):
    now = datetime.now(timezone.utc)
    raw, posture = await asyncio.gather(db.get_setting("orbit.engine.playbooks"), assessment.get_assessment())
    settings = PlaybookSettings.model_validate_json(raw) if raw else PlaybookSettings()
    catalyst_svc = getattr(request.app.state, "catalysts", None)
    unique = list(dict.fromkeys(request_body.conids))
    results = await asyncio.gather(
        *(_evaluate_analysis(cid, data, rs, settings, posture, now, catalyst_svc=catalyst_svc) for cid in unique),
        return_exceptions=True,
    )
    items: dict[str, dict] = {}
    errors: dict[str, str] = {}
    for cid, item in zip(unique, results):
        if isinstance(item, BaseException):
            errors[str(cid)] = str(item)
        else:
            items[str(cid)] = item
    return {"items": items, "errors": errors}


@router.get("/compare/{conid}")
async def comparison(conid: int, peers: list[int] = Query(default=[], max_length=3), data=Depends(get_product_data)):
    now = datetime.now(timezone.utc)
    metadata = await data.contract_info(conid)
    fetch_bars = getattr(data, "history_bars", data.history)
    stock = completed_bars(await fetch_bars(conid, "2y", "1d"), now)
    market_id = await data.get_conid("SPY", sec_type="STK")
    sector = metadata.get("sector_etf")
    try:
        sector_id = await data.get_conid(sector, sec_type="STK") if sector else None
    except (IBKRError, SymbolNotFoundError):
        sector_id = None
    ids = {market_id, *peers, *([sector_id] if sector_id else [])}
    histories = await asyncio.gather(*(history_or_empty(data, cid, "2y", "1d", include_earliest=False) for cid in sorted(ids)))
    completed = {cid: completed_bars(history, now) for cid, history in zip(sorted(ids), histories)}
    common = {b["date"] for b in stock}
    for bars in completed.values():
        if bars:
            common &= {b["date"] for b in bars}
    aligned_stock = [b for b in stock if b["date"] in common]
    results = {cid: compare(aligned_stock, [b for b in bars if b["date"] in common]) for cid, bars in completed.items()}
    return {"conid": conid, "source": "tws", "sector_symbol": sector, "sector_source": metadata.get("sector_etf_source"),
            "market": results[market_id],
            "sector": results[sector_id] if sector_id else {"status": "unavailable", "reason": "Sector mapping or history unavailable"},
            "peers": [{"conid": cid, **results[cid]} for cid in peers]}


@router.get("/compare/{conid}/snapshot")
async def compare_snapshot(conid: int, timeframe: ChartTimeframe = "1min", data=Depends(get_product_data)):
    if conid <= 0:
        raise HTTPException(422, detail="A valid stock contract is required.")
    return await comparison_snapshot(data, conid, timeframe, now=datetime.now(timezone.utc))


@router.get("/chart/{conid}")
async def chart(
    conid: int,
    timeframe: ChartTimeframe = "1d",
    include_extended: bool = False,
    data=Depends(get_product_data),
):
    from services.agent_chart_review import register_chart
    from services.comparison_registry import extract_scope_guard

    adapter = getattr(data, "adapter", None)
    guard = extract_scope_guard(adapter)
    result = await chart_evidence(data, conid, timeframe, include_extended=include_extended)
    register_chart(adapter, guard, result, include_extended)
    return result


@router.get("/microstructure/{conid}")
async def microstructure(
    conid: int,
    adapter=Depends(get_tws_adapter),
    data=Depends(get_product_data),
):
    from services.microstructure import build_microstructure_snapshot
    if conid <= 0:
        raise HTTPException(422, detail="A valid contract is required.")
    return await build_microstructure_snapshot(adapter, data, conid, datetime.now(timezone.utc))


async def _chart_lines(adapter, conid, timeframe):
    async with aclosing(chart_updates(adapter, conid, timeframe)) as updates:
        async for update in updates:
            yield json.dumps(update, separators=(",", ":")) + "\n"


@router.get("/chart/{conid}/stream")
async def chart_stream(conid: int, timeframe: ChartTimeframe = "1d", adapter=Depends(get_tws_adapter)):
    if conid <= 0 or timeframe not in LIVE_CHART_TIMEFRAMES:
        raise HTTPException(422, detail="This chart interval supports completed candles only.")
    return StreamingResponse(_chart_lines(adapter, conid, timeframe),
                             media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})


@router.get("/candidates")
async def candidates(db=Depends(get_db), rs=Depends(get_rs_leaders)):
    snapshot = rs.get_snapshot()
    pool = {item.conid: {"conid": item.conid, "symbol": item.symbol, "name": item.company_name,
                         "lists": [], "leader": True} for item in snapshot.items if item.conid}
    lists = await db.local_watchlists()
    for watchlist in lists:
        for row in await db.local_watchlist_rows(watchlist["id"]):
            cid = row["conid"]
            pool.setdefault(cid, {"conid": cid, "symbol": row.get("symbol", str(cid)),
                                  "name": row.get("name", ""), "lists": [], "leader": False})
            pool[cid]["lists"].append(watchlist["id"])
    return {"items": list(pool.values()), "watchlists": lists, "rs": snapshot}


async def _live_action(operation):
    try:
        return await operation()
    except PlanBlockedError as exc:
        raise HTTPException(
            409,
            detail={
                "code": "guardrail_blocked",
                "blocks": exc.blocks,
                "message": "Guardrails blocked this risk-adding action. Nothing was sent.",
            },
        ) from None
    except PlanConflict as exc:
        raise HTTPException(409, detail={"code": "plan_conflict", "message": str(exc)}) from None
    except KeyError as exc:
        raise HTTPException(404, detail={"message": str(exc).strip("'") or "Not found"}) from None
    except TwsPlaceOrderGuardError as exc:
        raise HTTPException(409, detail={"code": exc.error_code, "message": f"Broker safety guard blocked action ({exc.error_code})."}) from None
    except ValueError as exc:
        raise HTTPException(422, detail={"message": str(exc)}) from None
    except (IBKRConnectionError, IBKRError, RuntimeError, TimeoutError) as exc:
        raise HTTPException(
            503,
            detail={"code": "gateway_disconnected", "message": str(exc) or "Gateway is disconnected. Resting orders remain at IBKR until reconnect."},
        ) from None


@router.get("/live")
async def live_snapshot(service=Depends(live_service)):
    return await _live_action(service.live_snapshot)


@router.post("/live/trades/{plan_id}/tighten")
async def live_tighten(plan_id: str, request: TightenStopRequest | None = None, service=Depends(live_service)):
    return await _live_action(lambda: service.tighten_stop(plan_id, request.new_stop if request else None))


@router.post("/live/trades/{plan_id}/stop-to-entry")
async def live_stop_to_entry(plan_id: str, service=Depends(live_service)):
    return await _live_action(lambda: service.stop_to_entry(plan_id))


@router.post("/live/trades/{plan_id}/widen-preview")
async def live_widen_preview(plan_id: str, request: WidenPreviewRequest, service=Depends(live_service)):
    return await _live_action(lambda: service.widen_preview(plan_id, request.new_stop))


@router.post("/live/trades/{plan_id}/widen")
async def live_widen(plan_id: str, request: WidenStopRequest, service=Depends(live_service)):
    return await _live_action(lambda: service.widen_stop(plan_id, request.new_stop, request.expected_stop, request.reason))


@router.post("/live/trades/{plan_id}/fork")
async def live_fork(plan_id: str, request: ForkChoiceRequest, service=Depends(live_service)):
    return await _live_action(lambda: service.resolve_fork(plan_id, request.choice, auto_expired=request.auto_expired))


@router.post("/live/trades/{plan_id}/exit")
async def live_exit(plan_id: str, service=Depends(live_service)):
    return await _live_action(lambda: service.exit_trade(plan_id))


@router.post("/live/option-exits/preview", response_model=OptionExitPreview)
async def preview_option_exit(request: OptionExitRequest, service=Depends(engine)):
    return await _live_action(lambda: OptionManagementService(service).preview_option_exit(request))


@router.post("/live/option-exits/submit", response_model=OptionExitResult)
async def submit_option_exit(request: ConfirmedOptionExit, service=Depends(engine)):
    return await _live_action(lambda: OptionManagementService(service).submit_option_exit(request))


@router.post("/live/option-exits/cancel", response_model=OptionExitResult)
async def cancel_option_exit(request: CancelOptionExit, service=Depends(engine)):
    return await _live_action(lambda: OptionManagementService(service).cancel_option_exit(request))


@router.get("/live/option-exits/{plan_id}", response_model=OptionExitStatus)
async def option_exit_status(plan_id: str, service=Depends(engine)):
    return await _live_action(lambda: OptionManagementService(service).option_exit_status(plan_id))


@router.post("/live/trades/{plan_id}/cancel-remainder")
async def live_cancel_remainder(plan_id: str, service=Depends(live_service)):
    return await _live_action(lambda: service.cancel_remainder(plan_id))


@router.post("/live/flatten-orbit")
async def live_flatten_orbit(service=Depends(live_service)):
    return await _live_action(service.flatten_orbit)


@router.post("/live/holdings/{conid}/close")
async def live_close_holding(conid: int, service=Depends(live_service)):
    return await _live_action(lambda: service.close_holding(conid))


@router.post("/live/holdings/{conid}/trim")
async def live_trim_holding(conid: int, request: PartialTrimRequest, service=Depends(live_service)):
    return await _live_action(lambda: service.trim_holding(conid, request.fraction))


@router.post("/live/holdings/{conid}/protect")
async def live_protect_holding(conid: int, request: ProtectHoldingRequest, service=Depends(live_service)):
    return await _live_action(lambda: service.protect_holding(conid, request.stop_price))


@router.post("/live/working-orders/{order_id}/cancel")
async def live_cancel_working(order_id: int, request: WorkingOrderCancelRequest | None = None, service=Depends(live_service)):
    return await _live_action(
        lambda: service.cancel_working_order(order_id, confirmed_hold=bool(request and request.confirmed_hold))
    )


@router.get("/live/working-orders/{order_id}/cancellation")
async def live_working_order_cancellation(order_id: int, service=Depends(live_service)):
    return await _live_action(lambda: service.working_order_cancellation_status(order_id))


@router.get("/live/trades/{plan_id}/stop-presets")
async def live_stop_presets(plan_id: str, service=Depends(live_service)):
    from services.plan_live_actions import trade_stop_presets
    return await _live_action(lambda: trade_stop_presets(service, plan_id))


@router.post("/live/trades/{plan_id}/trailing-stop")
async def live_trailing_stop(plan_id: str, request: TrailingStopRequest, service=Depends(live_service)):
    from services.plan_live_actions import convert_to_trailing_stop
    return await _live_action(
        lambda: convert_to_trailing_stop(
            service,
            plan_id,
            order_type=request.order_type,
            trail_amount=request.trail_amount,
            trail_percent=request.trail_percent,
            limit_offset=request.limit_offset,
        )
    )


@router.post("/live/trades/{plan_id}/trim")
async def live_partial_trim(plan_id: str, request: PartialTrimRequest, service=Depends(live_service)):
    from services.plan_live_actions import partial_trim
    return await _live_action(lambda: partial_trim(service, plan_id, request.fraction))


@router.post("/live/holdings/{conid}/adopt")
async def live_adopt_holding(conid: int, request: AdoptHoldingRequest, service=Depends(live_service)):
    from services.plan_live_actions import adopt_holding
    return await _live_action(
        lambda: adopt_holding(
            service,
            conid,
            stop=request.stop,
            targets=request.targets,
            horizon=request.horizon,
            playbook=request.playbook,
        )
    )
