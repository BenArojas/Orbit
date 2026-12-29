"""Trusted desktop entry points. No agent may call these routes itself."""
import json
import re
import sys
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import ValidationError

from deps import get_db, get_market_assessment, get_rs_leaders, get_tws_adapter
from domain.agent_controls import control_context
from domain.agent_inline_cards import build_inline_card, build_tool_progress, parse_tool_symbol
from domain.agent_order_intent import requests_order_action
from models.agent_brief import SessionBriefRequest, SessionBriefResponse
from models.agent_challenge import (
    MAX_CHALLENGE_BODY_BYTES,
    ChallengeReply,
    ChallengeRequest,
)
from models.agent_hitl import HitlResumeRequest
from models.agent_rag import RagIndexStatus
from models.agent_runtime import (
    AgentModelCatalog, AgentReply, AgentSettings, AgentStatus, AgentStreamChunk, AgentTurn, CheckInPage,
    CritiqueRequest, CritiqueResponse, DebriefRequest, DebriefResponse, KeyInput, ProviderId, ProviderSelection,
)
from request_cancellation import ClientDisconnected, run_cancelling_on_disconnect
from services.agent_challenge import ComparisonChallengeService
from services.agent_chat_history import answered_turn, history_scope, prior_dialogue
from services.agent_checkins import list_checkins
from services.agent_coaching import run_devils_advocate, run_eod_debrief
from services.agent_analytics_graph import stream_analytics_query
from services.agent_graph import stream_hitl_proposal, stream_hitl_resume
from services.agent_rag_graph import stream_rag_search
from services.agent_specialist_graph import stream_specialist_investigation
from services.agent_thesis_graph import stream_thesis_builder, stream_thesis_resume
from services.rag_store import ensure_rag_store
from services.agent_keychain import KeychainUnavailable
from services.agent_memory import behavioral_memory_preview, memory_preview
from services.agent_model_catalog import MODEL_POLICY, CatalogChecks, CatalogUnavailable, model_readiness
from services.agent_privacy import build_model_context, load_settings, save_settings
from services.agent_provider import ProviderOutputLimit, ProviderUnavailable
from services.agent_review_context import ForegroundReview, local_review
from domain.agent_theme_tools import THEME_TOOL_NAMES, THEME_TOOLS, execute_theme_tool
from services.agent_session_brief import run_session_brief

router = APIRouter(prefix="/agent", tags=["agent"])
BLOCKED = "Blocked order action. Only you can place, change, or cancel orders in Orbit."
UNAVAILABLE = "Agent unavailable. You can still use Plans, Live, and alerts without it."
OUTPUT_LIMIT_MSG = "The model ran out of space for its answer. Try asking about one detail at a time."

QUOTE_TOOL = {
    "type": "function", "name": "market_quote", "description": "Read a US stock quote.",
    "parameters": {"type": "object", "properties": {"symbol": {"type": "string"}},
                   "required": ["symbol"], "additionalProperties": False},
    "strict": True,
}
TECHNICALS_TOOL = {
    "type": "function", "name": "ticker_technicals",
    "description": "Read completed daily technicals (SMAs, 20-day ADR %, relative strength, market stance, earnings days) for a US stock.",
    "parameters": {"type": "object", "properties": {"symbol": {"type": "string"}},
                   "required": ["symbol"], "additionalProperties": False},
    "strict": True,
}
PLAYBOOK_TOOL = {
    "type": "function", "name": "playbook_evaluation",
    "description": "Read Orbit playbook rule-by-rule pass/fail checks for a US stock.",
    "parameters": {
        "type": "object",
        "properties": {
            "symbol": {"type": "string"},
            "playbook_id": {"type": ["string", "null"], "enum": ["lpb", "bo", "bor", "ath", "orb", None]},
        },
        "required": ["symbol", "playbook_id"],
        "additionalProperties": False,
    },
    "strict": True,
}
PROPOSE_ALERT_TOOL = {
    "type": "function", "name": "propose_price_alert",
    "description": "Propose a local Orbit price alert for human confirmation. Never saves without user confirmation.",
    "parameters": {
        "type": "object",
        "properties": {
            "symbol": {"type": "string"},
            "price": {"type": "number"},
            "direction": {"type": "string", "enum": ["crosses_above", "crosses_below"]},
            "note": {"type": ["string", "null"]},
        },
        "required": ["symbol", "price", "direction", "note"],
        "additionalProperties": False,
    },
    "strict": True,
}
PROPOSE_DRAFT_TOOL = {
    "type": "function", "name": "propose_plan_draft",
    "description": "Propose a local PlanEngine-sized stock plan draft for human confirmation. Never places orders or saves without user confirmation.",
    "parameters": {
        "type": "object",
        "properties": {
            "symbol": {"type": "string"},
            "horizon": {"type": "string", "enum": ["intraday", "swing"]},
            "risk_budget": {"type": ["number", "null"]},
            "playbook_id": {"type": ["string", "null"], "enum": ["lpb", "bo", "bor", "ath", "orb", None]},
        },
        "required": ["symbol", "horizon", "risk_budget", "playbook_id"],
        "additionalProperties": False,
    },
    "strict": True,
}
START_THESIS_TOOL = {
    "type": "function", "name": "start_thesis_builder",
    "description": "Start an interactive local thesis-to-plan builder that extracts ticker/horizon/risk, builds up to three PlanEngine alternatives, and asks the human to pick which local draft(s) to save. Never places orders.",
    "parameters": {
        "type": "object",
        "properties": {
            "notes": {"type": "string"},
            "symbol": {"type": ["string", "null"]},
            "horizon": {"type": ["string", "null"], "enum": ["intraday", "swing", None]},
            "risk_budget": {"type": ["number", "null"]},
        },
        "required": ["notes", "symbol", "horizon", "risk_budget"],
        "additionalProperties": False,
    },
    "strict": True,
}
SEARCH_MEMORY_TOOL = {
    "type": "function",
    "name": "search_trading_memory",
    "description": "Search the user's local Orbit trade history, journal notes, end-of-day debriefs, and playbook notes with clickable citations.",
    "parameters": {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "source_kinds": {
                "type": ["array", "null"],
                "items": {"type": "string", "enum": ["trade", "debrief", "playbook"]},
            },
            "symbol": {"type": ["string", "null"]},
            "playbook_id": {"type": ["string", "null"], "enum": ["lpb", "bo", "bor", "ath", "orb", None]},
            "limit": {"type": ["integer", "null"]},
        },
        "required": ["query", "source_kinds", "symbol", "playbook_id", "limit"],
        "additionalProperties": False,
    },
    "strict": True,
}
ANALYZE_REVIEW_TOOL = {
    "type": "function",
    "name": "analyze_review_sql",
    "description": "Run a safe read-only SQL analytics query over the user's Orbit trade history, debriefs, and playbooks to render an inline table or chart card.",
    "parameters": {
        "type": "object",
        "properties": {
            "question": {"type": "string"},
            "preferred_view": {"type": ["string", "null"], "enum": ["table", "bar", "line", None]},
        },
        "required": ["question", "preferred_view"],
        "additionalProperties": False,
    },
    "strict": True,
}
SPECIALIST_INVESTIGATION_TOOL = {
    "type": "function",
    "name": "run_specialist_investigation",
    "description": "Run parallel read-only specialist checks (playbooks, catalysts, opt-in portfolio risk, and local trade memory) for a US stock and render an inline investigation card.",
    "parameters": {
        "type": "object",
        "properties": {
            "symbol": {"type": "string"},
            "playbook_id": {"type": ["string", "null"], "enum": ["lpb", "bo", "bor", "ath", "orb", None]},
            "focus": {"type": ["string", "null"], "enum": ["full", "catalysts", "risk", None]},
        },
        "required": ["symbol", "playbook_id", "focus"],
        "additionalProperties": False,
    },
    "strict": True,
}
TOOLS = [QUOTE_TOOL, TECHNICALS_TOOL, PLAYBOOK_TOOL, *THEME_TOOLS]
LOCAL_STREAM_TOOLS = [
    SEARCH_MEMORY_TOOL, ANALYZE_REVIEW_TOOL, SPECIALIST_INVESTIGATION_TOOL,
    PROPOSE_ALERT_TOOL, PROPOSE_DRAFT_TOOL, START_THESIS_TOOL,
]
STREAM_TOOLS = [*TOOLS, *LOCAL_STREAM_TOOLS]
ALLOWED_TOOLS = {"market_quote", "ticker_technicals", "playbook_evaluation", *THEME_TOOL_NAMES}
RAG_TOOLS = {"search_trading_memory"}
ANALYTICS_TOOLS = {"analyze_review_sql"}
SPECIALIST_TOOLS = {"run_specialist_investigation"}
HITL_TOOLS = {"propose_price_alert", "propose_plan_draft", "start_thesis_builder"}


@dataclass(frozen=True)
class _PreparedChat:
    settings: AgentSettings
    connection: ProviderSelection
    key: str
    scope: str
    message: str
    data: dict[str, Any]
    mcp: Any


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


def _ndjson_line(chunk: AgentStreamChunk) -> str:
    return chunk.model_dump_json(exclude_none=True) + "\n"


def _recoverable_turn_errors() -> tuple[type[BaseException], ...]:
    base: tuple[type[BaseException], ...] = (
        KeychainUnavailable,
        ProviderUnavailable,
        TimeoutError,
        RuntimeError,
    )
    fastmcp_exc = sys.modules.get("fastmcp.exceptions")
    err_cls = getattr(fastmcp_exc, "FastMCPError", None)
    return (*base, err_cls) if isinstance(err_cls, type) else base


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
        memory=await memory_preview(db, settings.memory_level),
        behavioral_memory=await behavioral_memory_preview(db, settings.memory_level),
        readiness=readiness, model_policy=MODEL_POLICY,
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


@router.get("/rag/status", response_model=RagIndexStatus)
async def rag_status(request: Request) -> RagIndexStatus:
    store = await ensure_rag_store(request.app.state)
    return await store.status()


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
        return AgentReply(status="unavailable", content=OUTPUT_LIMIT_MSG)
    except _recoverable_turn_errors():
        return AgentReply(status="unavailable", content=UNAVAILABLE)


@router.post("/turn/stream")
async def turn_stream(value: AgentTurn, request: Request, db=Depends(get_db)) -> StreamingResponse:
    return StreamingResponse(
        _stream_turn_ndjson(value, request, db),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store"},
    )


@router.post("/turn/resume")
async def turn_resume(value: HitlResumeRequest, request: Request, db=Depends(get_db)) -> StreamingResponse:
    async def _lines():
        resumer = stream_thesis_resume if value.graph_kind == "thesis" else stream_hitl_resume
        async for chunk in resumer(state=request.app.state, db=db, request=value):
            yield _ndjson_line(chunk)
    return StreamingResponse(_lines(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})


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


@router.post("/brief", response_model=SessionBriefResponse)
async def brief(value: SessionBriefRequest, request: Request, db=Depends(get_db)) -> SessionBriefResponse:
    return await run_session_brief(request.app.state, db, value)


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


def _tools_followup(results: list[tuple[str, Any]], message: str, controls) -> dict[str, Any]:
    visible = f"Orbit controls: {json.dumps(control_context(controls))}\n" if controls else ""
    if len(results) == 1 and results[0][0] == "market_quote":
        header = f"Orbit market quote: {json.dumps(results[0][1], default=str)}"
    else:
        bundled = [{"tool": name, "result": payload} for name, payload in results]
        header = f"Orbit market data: {json.dumps(bundled, default=str)}"
    return {"input": f"{header}\n{visible}User message: {message}"}


async def _prepare_chat_turn(value: AgentTurn, state: Any, db: Any) -> _PreparedChat | AgentReply:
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
    context = await build_model_context(
        db, lambda: _holdings(state.tws_adapter), checkin,
        connection=connection, workspace=value.workspace, controls=value.controls, state=state,
    )
    message = value.message.replace(key, "[redacted]")
    await _guard_history(value, state, db, settings, key, scope)
    dialogue = prior_dialogue(value, scope)
    data = {"input": f"{dialogue}Orbit context: {context}\nUser message: {message}"}
    mcp = getattr(state, "agent_mcp", None) if connection.supports_tools else None
    return _PreparedChat(settings, connection, key, scope, message, data, mcp)


def _valid_tool_calls(calls: tuple[tuple[str, str], ...], mcp: Any) -> bool:
    return mcp is not None and 1 <= len(calls) <= 3 and all(name in ALLOWED_TOOLS for name, _ in calls)


def _valid_stream_tool_calls(calls: tuple[tuple[str, str], ...], mcp: Any) -> bool:
    if not (1 <= len(calls) <= 3):
        return False
    hitl = [name for name, _ in calls if name in HITL_TOOLS]
    if len(hitl) > 1:
        return False
    reads = [name for name, _ in calls if name in ALLOWED_TOOLS]
    rags = [name for name, _ in calls if name in RAG_TOOLS]
    analytics = [name for name, _ in calls if name in ANALYTICS_TOOLS]
    specialists = [name for name, _ in calls if name in SPECIALIST_TOOLS]
    if len(hitl) + len(reads) + len(rags) + len(analytics) + len(specialists) != len(calls):
        return False
    return not reads or mcp is not None


async def _execute_tool_calls(mcp: Any, calls: tuple[tuple[str, str], ...]) -> list[tuple[str, Any]]:
    results: list[tuple[str, Any]] = []
    for name, raw_args in calls:
        results.append((name, await _execute_single_tool(mcp, name, raw_args)))
    return results


async def _execute_single_tool(mcp: Any, name: str, raw_args: str) -> Any:
    if name in THEME_TOOL_NAMES:
        return await execute_theme_tool(mcp, name, raw_args)
    try:
        values = json.loads(raw_args)
        if not isinstance(values, dict) or "symbol" not in values:
            raise ValueError
        sym = values["symbol"]
        if not isinstance(sym, str) or not re.fullmatch(r"[A-Z][A-Z0-9.]{0,9}", sym):
            raise ValueError
        if name in {"market_quote", "ticker_technicals"} and set(values) != {"symbol"}:
            raise ValueError
        if name == "playbook_evaluation":
            if not set(values).issubset({"symbol", "playbook_id"}):
                raise ValueError
            if values.get("playbook_id") not in {None, "lpb", "bo", "bor", "ath", "orb"}:
                raise ValueError
    except (ValueError, TypeError):
        return {"status": "unavailable"}
    if hasattr(mcp, "call"):
        pb = values.get("playbook_id")
        args = {"symbol": sym, **({"playbook_id": pb} if name == "playbook_evaluation" and pb else {})}
        return await mcp.call(name, args)
    if name == "market_quote" and hasattr(mcp, "quote"):
        return await mcp.quote(sym)
    if name == "ticker_technicals" and hasattr(mcp, "ticker_technicals"):
        return await mcp.ticker_technicals(sym)
    if name == "playbook_evaluation" and hasattr(mcp, "playbook_evaluation"):
        return await mcp.playbook_evaluation(sym, values.get("playbook_id"))
    return {"status": "unavailable"}


async def _turn(value: AgentTurn, state: Any, db: Any) -> AgentReply:
    prepared = await _prepare_chat_turn(value, state, db)
    if isinstance(prepared, AgentReply):
        return prepared
    req_data = {**prepared.data, "tools": TOOLS} if prepared.mcp else prepared.data
    result = await state.agent_provider.run("chat", req_data, key=prepared.key, connection=prepared.connection)
    if result.calls:
        if not _valid_tool_calls(result.calls, prepared.mcp):
            return AgentReply(status="blocked", content=BLOCKED)
        tool_results = await _execute_tool_calls(prepared.mcp, result.calls)
        if (await load_settings(db)).connection != prepared.connection:
            raise ProviderUnavailable
        # Do not resend private context that could have been revoked during the tool call.
        result = await state.agent_provider.run(
            "chat", _tools_followup(tool_results, prepared.message, value.controls),
            key=prepared.key, connection=prepared.connection,
        )
        if result.calls:
            return AgentReply(status="blocked", content=BLOCKED)
    await _guard_history(value, state, db, prepared.settings, prepared.key, prepared.scope)
    return answered_turn(prepared.scope, value, result.text.replace(prepared.key, "[redacted]"), prepared.key)


async def _stream_tool_calls(
    mcp: Any,
    calls: tuple[tuple[str, str], ...],
    results_out: list[tuple[str, Any]],
):
    for index, (name, raw_args) in enumerate(calls):
        symbol = parse_tool_symbol(raw_args)
        running = build_tool_progress(index, name, symbol, "running")
        if running is not None:
            yield _ndjson_line(AgentStreamChunk(type="progress", id=running.id, progress=running))
        payload = await _execute_single_tool(mcp, name, raw_args)
        results_out.append((name, payload))
        card = build_inline_card(index, name, symbol, payload)
        if card is not None:
            yield _ndjson_line(AgentStreamChunk(type="card", id=card.id, card=card))
        done = build_tool_progress(index, name, symbol, "done")
        if done is not None:
            yield _ndjson_line(AgentStreamChunk(type="progress", id=done.id, progress=done))


async def _stream_followup_deltas(
    prepared: _PreparedChat,
    tool_results: list[tuple[str, Any]],
    value: AgentTurn,
    state: Any,
    parts: list[str],
):
    followup = _tools_followup(tool_results, prepared.message, value.controls)
    async for kind, payload in state.agent_provider.stream_events(
        "chat", followup, key=prepared.key, connection=prepared.connection,
    ):
        if kind == "calls":
            yield _ndjson_line(AgentStreamChunk(type="done", reply=AgentReply(status="blocked", content=BLOCKED)))
            return
        clean = payload.replace(prepared.key, "[redacted]")
        parts.append(clean)
        yield _ndjson_line(AgentStreamChunk(type="delta", delta=clean))


async def _stream_specialist_calls(
    specialist_calls: tuple[tuple[str, str], ...],
    start_offset: int,
    prepared: _PreparedChat,
    state: Any,
    db: Any,
    tool_results: list[tuple[str, Any]],
):
    for offset, (name, raw_args) in enumerate(specialist_calls, start=start_offset):
        async for event_kind, event_val in stream_specialist_investigation(
            state=state,
            db=db,
            mcp=prepared.mcp,
            raw_args=raw_args,
            share_positions=prepared.settings.share_positions,
            memory_level=prepared.settings.memory_level,
            index=offset,
            provider=prepared.connection.provider,
            key=prepared.key,
        ):
            if event_kind == "chunk":
                yield _ndjson_line(event_val)
            else:
                tool_results.append((name, event_val))


async def _stream_pending_calls(
    pending_calls: tuple[tuple[str, str], ...],
    prepared: _PreparedChat,
    value: AgentTurn,
    state: Any,
    db: Any,
    parts: list[str],
):
    if not _valid_stream_tool_calls(pending_calls, prepared.mcp):
        yield _ndjson_line(AgentStreamChunk(type="done", reply=AgentReply(status="blocked", content=BLOCKED)))
        return
    read_calls = tuple(c for c in pending_calls if c[0] in ALLOWED_TOOLS)
    rag_calls = tuple(c for c in pending_calls if c[0] in RAG_TOOLS)
    analytics_calls = tuple(c for c in pending_calls if c[0] in ANALYTICS_TOOLS)
    specialist_calls = tuple(c for c in pending_calls if c[0] in SPECIALIST_TOOLS)
    hitl_calls = tuple(c for c in pending_calls if c[0] in HITL_TOOLS)
    tool_results: list[tuple[str, Any]] = []
    if read_calls:
        async for line in _stream_tool_calls(prepared.mcp, read_calls, tool_results):
            yield line
    for offset, (name, raw_args) in enumerate(rag_calls, start=len(read_calls)):
        async for event_kind, event_val in stream_rag_search(
            state=state,
            db=db,
            raw_args=raw_args,
            memory_level=prepared.settings.memory_level,
            index=offset,
            provider=prepared.connection.provider,
            key=prepared.key,
            include_usd=prepared.settings.share_positions,
        ):
            if event_kind == "chunk":
                yield _ndjson_line(event_val)
            else:
                tool_results.append((name, event_val))
    for offset, (name, raw_args) in enumerate(analytics_calls, start=len(read_calls) + len(rag_calls)):
        async for event_kind, event_val in stream_analytics_query(
            state=state,
            db=db,
            raw_args=raw_args,
            memory_level=prepared.settings.memory_level,
            index=offset,
            connection=prepared.connection,
            key=prepared.key,
            include_usd=prepared.settings.share_positions,
        ):
            if event_kind == "chunk":
                yield _ndjson_line(event_val)
            else:
                tool_results.append((name, event_val))
    if specialist_calls:
        start_offset = len(read_calls) + len(rag_calls) + len(analytics_calls)
        async for line in _stream_specialist_calls(specialist_calls, start_offset, prepared, state, db, tool_results):
            yield line
    if hitl_calls:
        name, raw_args = hitl_calls[0]
        if name == "start_thesis_builder":
            async for chunk in stream_thesis_builder(
                state=state, db=db, raw_args=raw_args, thread_id=value.thread_id, connection=prepared.connection,
            ):
                yield _ndjson_line(chunk)
            return
        async for chunk in stream_hitl_proposal(state=state, db=db, tool_name=name, raw_args=raw_args, thread_id=value.thread_id):
            yield _ndjson_line(chunk)
        return
    if (await load_settings(db)).connection != prepared.connection:
        raise ProviderUnavailable
    async for line in _stream_followup_deltas(prepared, tool_results, value, state, parts):
        yield line


async def _stream_chat_turn(value: AgentTurn, state: Any, db: Any):
    prepared = await _prepare_chat_turn(value, state, db)
    if isinstance(prepared, AgentReply):
        yield _ndjson_line(AgentStreamChunk(type="done", reply=prepared))
        return
    tools = STREAM_TOOLS if prepared.mcp else LOCAL_STREAM_TOOLS
    req_data = {**prepared.data, "tools": tools} if prepared.connection.supports_tools else prepared.data
    parts: list[str] = []
    pending_calls: tuple[tuple[str, str], ...] = ()
    async for kind, payload in state.agent_provider.stream_events(
        "chat", req_data, key=prepared.key, connection=prepared.connection,
    ):
        if kind == "calls":
            pending_calls = payload
        elif kind == "delta":
            clean = payload.replace(prepared.key, "[redacted]")
            parts.append(clean)
            yield _ndjson_line(AgentStreamChunk(type="delta", delta=clean))
    if pending_calls:
        terminated = False
        async for line in _stream_pending_calls(pending_calls, prepared, value, state, db, parts):
            yield line
            if '"type":"done"' in line:
                terminated = True
        if terminated:
            return
    await _guard_history(value, state, db, prepared.settings, prepared.key, prepared.scope)
    reply = answered_turn(prepared.scope, value, "".join(parts).replace(prepared.key, "[redacted]"), prepared.key)
    yield _ndjson_line(AgentStreamChunk(type="done", reply=reply))


async def _stream_turn_ndjson(value: AgentTurn, request: Request, db: Any):
    if requests_order_action(value.message):
        yield _ndjson_line(AgentStreamChunk(type="done", reply=AgentReply(status="blocked", content=BLOCKED)))
        return
    try:
        if value.selection:
            state = request.app.state
            if not hasattr(state, "agent_review"):
                state.agent_review = ForegroundReview()
            reply = await state.agent_review.explain(value, state=state, db=db, checks=_checks(request))
            if reply.status == "answered" and reply.content:
                yield _ndjson_line(AgentStreamChunk(type="delta", delta=reply.content))
            yield _ndjson_line(AgentStreamChunk(type="done", reply=reply))
            return
        async for line in _stream_chat_turn(value, request.app.state, db):
            yield line
    except ProviderOutputLimit:
        yield _ndjson_line(AgentStreamChunk(type="done", reply=AgentReply(status="unavailable", content=OUTPUT_LIMIT_MSG)))
    except _recoverable_turn_errors():
        yield _ndjson_line(AgentStreamChunk(type="done", reply=AgentReply(status="unavailable", content=UNAVAILABLE)))


async def _holdings(adapter):
    if not adapter.is_connected():
        return None
    snapshot = adapter.get_reconciliation()
    return [{"symbol": p.symbol, "quantity": p.position, "unrealized_pnl": p.unrealized_pnl,
             "realized_pnl": getattr(p, "realized_pnl", None)} for p in snapshot.positions] if snapshot else None
