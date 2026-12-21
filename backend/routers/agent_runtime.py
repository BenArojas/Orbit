"""Trusted desktop entry points. No agent may call these routes itself."""
import json
import re

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastmcp.exceptions import FastMCPError
from pydantic import ValidationError

from deps import get_db, get_market_assessment, get_rs_leaders, get_tws_adapter
from domain.agent_controls import control_context
from domain.agent_order_intent import requests_order_action
from models.agent_challenge import (
    MAX_CHALLENGE_BODY_BYTES,
    ChallengeReply,
    ChallengeRequest,
)
from models.agent_runtime import (
    AgentModelCatalog, AgentReply, AgentSettings, AgentStatus, AgentTurn, CheckInPage,
    CritiqueRequest, CritiqueResponse, DebriefRequest, DebriefResponse, KeyInput, ProviderId,
)
from request_cancellation import ClientDisconnected, run_cancelling_on_disconnect
from services.agent_challenge import ComparisonChallengeService
from services.agent_checkins import list_checkins
from services.agent_coaching import run_devils_advocate, run_eod_debrief
from services.agent_keychain import KeychainUnavailable
from services.agent_chat_history import answered_turn, history_scope, prior_dialogue
from services.agent_memory import memory_preview
from services.agent_model_catalog import MODEL_POLICY, CatalogChecks, CatalogUnavailable, model_readiness
from services.agent_review_context import ForegroundReview, local_review
from services.agent_privacy import build_model_context, load_settings, save_settings
from services.agent_provider import ProviderOutputLimit, ProviderUnavailable

router = APIRouter(prefix="/agent", tags=["agent"])
BLOCKED = "Blocked order action. Only you can place, change, or cancel orders in Orbit."
UNAVAILABLE = "Agent unavailable. You can still use Plans, Live, and alerts without it."
QUOTE_TOOL = {"type": "function", "name": "market_quote", "description": "Read a US stock quote.",
              "parameters": {"type": "object", "properties": {"symbol": {"type": "string"}},
                             "required": ["symbol"], "additionalProperties": False}, "strict": True}


def _checks(request: Request) -> CatalogChecks:
    state = request.app.state
    if not hasattr(state, "agent_catalog_checks"):
        state.agent_catalog_checks = CatalogChecks()
    return state.agent_catalog_checks


def _challenge_service(request: Request) -> ComparisonChallengeService:
    state = request.app.state
    if not hasattr(state, "agent_comparison_challenge"):
        state.agent_comparison_challenge = ComparisonChallengeService(
            provider=getattr(state, "agent_provider", None),
        )
    return state.agent_comparison_challenge


@router.get("/status")
async def status(request: Request, db=Depends(get_db)) -> AgentStatus:
    settings = await load_settings(db)
    connection = settings.connection
    credentials = {provider: await store.status() for provider, store in request.app.state.agent_keys.items()}
    readiness = model_readiness(connection, _checks(request).for_selection(connection))
    usable = readiness.state != "unavailable"
    return AgentStatus(
        settings=settings, credential=credentials[connection.provider], credentials=credentials,
        supports_images=usable and connection.supports_images, supports_tools=usable and connection.supports_tools,
        memory=await memory_preview(db, settings.memory_level), readiness=readiness, model_policy=MODEL_POLICY,
    )


@router.put("/settings")
async def settings(value: AgentSettings, request: Request, db=Depends(get_db)) -> AgentSettings:
    connection = value.connection
    readiness = model_readiness(connection, _checks(request).for_selection(connection))
    if readiness.state == "unavailable" and connection != (await load_settings(db)).connection:
        raise HTTPException(422, detail={"message": "This model is unavailable. Choose a different model."})
    with _challenge_service(request).route_change():
        saved = await save_settings(db, value)
        state = request.app.state
        state.agent_review_epoch = getattr(state, "agent_review_epoch", 0) + 1
        return saved


@router.get("/models")
async def model_catalog(provider: ProviderId, request: Request, response: Response) -> AgentModelCatalog:
    checks = _checks(request)
    generation = checks.generation(provider)
    try:
        key = await request.app.state.agent_keys[provider].load()
        if not key:
            raise HTTPException(409, detail={"message": "Save this provider’s API key to load its model list."})
        catalog = await request.app.state.agent_provider.list_models(provider, key=key)
    except KeychainUnavailable:
        raise HTTPException(503, detail={"message": "The provider’s key is unavailable in macOS Keychain."}) from None
    except CatalogUnavailable:
        raise HTTPException(503, detail={"message": "The model provider’s catalog is unavailable."}) from None
    if generation != checks.generation(provider):
        raise HTTPException(409, detail={"message": "The provider key changed. Reload the catalog."})
    checks.remember(catalog)
    response.headers["Cache-Control"] = "no-store"
    return catalog


@router.put("/key", status_code=204)
async def key_save(request: Request, provider: ProviderId = "openai"):
    # Never let FastAPI echo a failed credential payload in its validation response.
    try:
        value = KeyInput.model_validate(await request.json()).key.get_secret_value()
        if not value.isascii() or not re.fullmatch(r"[A-Za-z0-9_.-]+", value):
            raise ValueError
    except (ValidationError, ValueError):
        raise HTTPException(422, detail={"message": "Enter a valid API key."}) from None
    try:
        with _challenge_service(request).route_change():
            await request.app.state.agent_keys[provider].save(value)
            _checks(request).invalidate(provider)
    except KeychainUnavailable:
        raise HTTPException(503, detail={"message": "macOS Keychain is unavailable."}) from None


@router.delete("/key", status_code=204)
async def key_delete(request: Request, provider: ProviderId = "openai"):
    try:
        with _challenge_service(request).route_change():
            await request.app.state.agent_keys[provider].delete()
            _checks(request).invalidate(provider)
    except KeychainUnavailable:
        raise HTTPException(503, detail={"message": "macOS Keychain is unavailable."}) from None


@router.get("/check-ins")
async def checkins(request: Request) -> CheckInPage:
    return CheckInPage(items=await list_checkins(request.app.state))


@router.post("/turn", response_model_exclude_none=True)
async def turn(value: AgentTurn, request: Request, response: Response, db=Depends(get_db)) -> AgentReply:
    response.headers["Cache-Control"] = "no-store"
    if requests_order_action(value.message):
        return AgentReply(status="blocked", content=BLOCKED)
    try:
        if value.selection:
            state = request.app.state
            if not hasattr(state, "agent_review"):
                state.agent_review = ForegroundReview()
            work = state.agent_review.explain(value, state=state, db=db, checks=_checks(request))
            return await run_cancelling_on_disconnect(request, work, label="agent/review")
        return await _turn(value, request.app.state, db)
    except ClientDisconnected:
        raise HTTPException(499, detail="Client disconnected") from None
    except ProviderOutputLimit:
        return AgentReply(status="unavailable", content="The model ran out of space for its answer. Try asking about one detail at a time.")
    except (KeychainUnavailable, ProviderUnavailable, FastMCPError, TimeoutError, RuntimeError):
        return AgentReply(status="unavailable", content=UNAVAILABLE)


@router.post("/critique", response_model=CritiqueResponse, response_model_exclude_none=True)
async def critique(value: CritiqueRequest, request: Request, response: Response, db=Depends(get_db)) -> CritiqueResponse:
    response.headers["Cache-Control"] = "no-store"
    if value.selection:
        return await local_review(value.selection, state=request.app.state, db=db, checks=_checks(request))
    result = await run_devils_advocate(
        request.app.state, db,
        plan_id=value.plan_id, scenario_tree_id=value.scenario_tree_id, connection=value.connection,
    )
    if result is None:
        raise HTTPException(status_code=404, detail={"message": "Plan or scenario not found."})
    return result


@router.post("/debrief", response_model=DebriefResponse)
async def debrief(value: DebriefRequest, request: Request, db=Depends(get_db)) -> DebriefResponse:
    return await run_eod_debrief(
        request.app.state, db,
        session_date=value.date, include_ai=value.include_ai, connection=value.connection,
    )


def _unique_fields(pairs: list[tuple[str, object]]) -> dict:
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError
    return data


async def _parse_challenge_request(request: Request) -> ChallengeRequest:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_CHALLENGE_BODY_BYTES:
            raise HTTPException(422, detail={"message": "Invalid comparison challenge request."}, headers={"Cache-Control": "no-store"})
        body.extend(chunk)
    try:
        raw = json.loads(bytes(body).decode("utf-8"), object_pairs_hook=_unique_fields)
        return ChallengeRequest.model_validate(raw)
    except (ValueError, RecursionError):
        raise HTTPException(422, detail={"message": "Invalid comparison challenge request."}, headers={"Cache-Control": "no-store"}) from None


@router.post("/comparison/challenge", response_model=ChallengeReply)
async def comparison_challenge(
    request: Request,
    response: Response,
    adapter=Depends(get_tws_adapter),
    db=Depends(get_db),
    rs=Depends(get_rs_leaders),
    assessment=Depends(get_market_assessment),
) -> ChallengeReply:
    response.headers["Cache-Control"] = "no-store"
    parsed = await _parse_challenge_request(request)
    svc = _challenge_service(request)
    coro = svc.challenge(
        parsed,
        adapter=adapter,
        db=db,
        rs=rs,
        assessment=assessment,
        checks=_checks(request),
        keys=getattr(request.app.state, "agent_keys", {}),
    )
    try:
        return await run_cancelling_on_disconnect(request, coro, label="agent/comparison/challenge")
    except ClientDisconnected:
        raise HTTPException(499, detail="client disconnected") from None


async def _guard_history(value, state, db, settings, key, scope):
    if value.history is not None and (settings != await load_settings(db) or scope != history_scope(value, state, settings, key)):
        raise ProviderUnavailable


def _quote_followup(quote, message, controls):
    visible = f"Orbit controls: {json.dumps(control_context(controls))}\n" if controls else ""
    return {"input": f"Orbit market quote: {json.dumps(quote, default=str)}\n{visible}User message: {message}"}


async def _turn(value, state, db):
    settings = await load_settings(db)
    connection = settings.connection
    if value.connection is not None and value.connection != connection:
        return AgentReply(status="unavailable", content="The agent connection changed. Review it and send again.")
    key = await state.agent_keys[connection.provider].load()
    if not key:
        raise ProviderUnavailable
    checkin = next((item for item in await list_checkins(state) if item.id == value.checkin_id), None) if value.checkin_id else None
    if value.checkin_id and checkin is None:
        return AgentReply(status="unavailable", content="This check-in expired. You can still review the trade in Live.")
    scope = history_scope(value, state, settings, key)
    context = await build_model_context(db, lambda: _holdings(state.tws_adapter), checkin,
                                        connection=connection, workspace=value.workspace, controls=value.controls)
    message = value.message.replace(key, "[redacted]")
    await _guard_history(value, state, db, settings, key, scope)
    dialogue = prior_dialogue(value, scope)
    data = {"input": f"{dialogue}Orbit context: {context}\nUser message: {message}"}
    mcp = getattr(state, "agent_mcp", None) if connection.supports_tools else None
    result = await state.agent_provider.run("chat", {**data, "tools": [QUOTE_TOOL]} if mcp else data,
                                            key=key, connection=connection)
    if result.calls:
        if len(result.calls) != 1 or result.calls[0][0] != "market_quote" or mcp is None:
            return AgentReply(status="blocked", content=BLOCKED)
        quote = await _tool_quote(mcp, result.calls[0][1])
        if (await load_settings(db)).connection != connection:
            raise ProviderUnavailable
        # Do not resend private context that could have been revoked during the tool call.
        result = await state.agent_provider.run(
            "chat", _quote_followup(quote, message, value.controls),
            key=key, connection=connection,
        )
        if result.calls:
            return AgentReply(status="blocked", content=BLOCKED)
    await _guard_history(value, state, db, settings, key, scope)
    return answered_turn(scope, value, result.text.replace(key, "[redacted]"), key)


async def _tool_quote(mcp, args):
    try:
        values = json.loads(args)
        if set(values) != {"symbol"} or not re.fullmatch(r"[A-Z][A-Z0-9.]{0,9}", values["symbol"]):
            raise ValueError
    except (ValueError, TypeError):
        return {"status": "unavailable"}
    return await mcp.quote(values["symbol"])


async def _holdings(adapter):
    if not adapter.is_connected():
        return None
    snapshot = adapter.get_reconciliation()
    return [{"symbol": p.symbol, "quantity": p.position, "unrealized_pnl": p.unrealized_pnl,
             "realized_pnl": getattr(p, "realized_pnl", None)} for p in snapshot.positions] if snapshot else None
