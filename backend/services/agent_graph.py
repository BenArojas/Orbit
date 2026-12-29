"""Standalone LangGraph HITL pause-and-confirm workflow for local alerts & plan drafts."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Literal, TypedDict
from uuid import uuid4

# Enforce local-only execution before importing LangGraph.
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from domain.agent_inline_cards import build_tool_progress, parse_tool_symbol
from models.agent_hitl import (
    HitlAlertCard,
    HitlAlertEdits,
    HitlDraftCard,
    HitlDraftEdits,
    HitlResumeRequest,
)
from models.agent_runtime import AgentReply, AgentStreamChunk
from services.agent_checkpoint_store import checkpoint_thread_lock, ensure_checkpoint_saver
from services.agent_hitl_actions import (
    commit_plan_draft,
    commit_price_alert,
    prepare_plan_draft_proposal,
    prepare_price_alert_proposal,
)

HitlToolName = Literal["propose_price_alert", "propose_plan_draft"]


@dataclass(frozen=True)
class HitlRuntimeDeps:
    reads: Any
    db: Any
    adapter: Any
    scanner: Any = None


class HitlGraphState(TypedDict, total=False):
    tool_name: HitlToolName
    raw_args: str
    card_id: str
    thread_id: str
    interrupt_id: str | None
    card: dict[str, Any]
    decision: Literal["confirm", "cancel"] | None
    alert_edits: dict[str, Any] | None
    draft_edits: dict[str, Any] | None
    summary: str
    outcome: Literal["pending", "confirmed", "cancelled", "unavailable"]


def _emit(chunk: AgentStreamChunk) -> None:
    writer = get_stream_writer()
    writer(chunk)


def _deserialize_card(data: dict[str, Any]) -> HitlAlertCard | HitlDraftCard:
    if data.get("kind") == "hitl_alert":
        return HitlAlertCard.model_validate(data)
    return HitlDraftCard.model_validate(data)


def _parse_json_args(raw_args: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw_args)
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}


async def _prepare_card_from_tool(
    tool_name: HitlToolName,
    raw_args: str,
    card_id: str,
    thread_id: str,
    deps: HitlRuntimeDeps,
) -> HitlAlertCard | HitlDraftCard:
    args = _parse_json_args(raw_args)
    symbol = str(args.get("symbol") or "").strip().upper()
    if tool_name == "propose_price_alert":
        return await prepare_price_alert_proposal(
            card_id=card_id,
            thread_id=thread_id,
            symbol=symbol,
            price=args.get("price"),
            direction=args.get("direction", "crosses_above"),
            note=args.get("note"),
            reads=deps.reads,
            db=deps.db,
        )
    return await prepare_plan_draft_proposal(
        card_id=card_id,
        thread_id=thread_id,
        symbol=symbol,
        horizon=args.get("horizon") or "swing",
        risk_budget=args.get("risk_budget"),
        playbook_id=args.get("playbook_id"),
        reads=deps.reads,
        db=deps.db,
        adapter=deps.adapter,
    )


def _make_prepare_node(deps: HitlRuntimeDeps):
    async def prepare_proposal(state: HitlGraphState) -> HitlGraphState:
        tool_name = state["tool_name"]
        symbol = parse_tool_symbol(state["raw_args"])
        running = build_tool_progress(0, tool_name, symbol, "running")
        if running is not None:
            _emit(AgentStreamChunk(type="progress", id=running.id, progress=running))
        card = await _prepare_card_from_tool(
            tool_name, state["raw_args"], state["card_id"], state["thread_id"], deps,
        )
        done = build_tool_progress(0, tool_name, symbol, "done")
        if card.state == "unavailable":
            _emit(AgentStreamChunk(type="card", id=card.id, card=card))
            if done is not None:
                _emit(AgentStreamChunk(type="progress", id=done.id, progress=done))
            msg = card.error_message or f"Could not prepare proposal for {card.symbol}."
            return {"card": card.model_dump(mode="json"), "interrupt_id": None, "outcome": "unavailable", "summary": msg}
        interrupt_id = uuid4().hex
        pending = card.model_copy(update={"interrupt_id": interrupt_id})
        _emit(AgentStreamChunk(type="card", id=pending.id, card=pending))
        if done is not None:
            _emit(AgentStreamChunk(type="progress", id=done.id, progress=done))
        label = "price alert" if pending.kind == "hitl_alert" else "local plan draft"
        return {
            "card": pending.model_dump(mode="json"),
            "interrupt_id": interrupt_id,
            "outcome": "pending",
            "summary": f"Review and confirm the {pending.symbol} {label} above.",
        }

    return prepare_proposal


def _route_after_prepare(state: HitlGraphState) -> str:
    return END if state.get("outcome") == "unavailable" else "await_confirmation"


async def _await_confirmation(state: HitlGraphState) -> HitlGraphState:
    resume = interrupt({
        "interrupt_id": state.get("interrupt_id"),
        "card_id": state["card_id"],
        "thread_id": state["thread_id"],
    })
    decision = resume.get("decision") if isinstance(resume, dict) else "cancel"
    return {
        "decision": "confirm" if decision == "confirm" else "cancel",
        "alert_edits": resume.get("alert_edits") if isinstance(resume, dict) else None,
        "draft_edits": resume.get("draft_edits") if isinstance(resume, dict) else None,
    }


def _route_after_decision(state: HitlGraphState) -> str:
    return "execute_confirmed_action" if state.get("decision") == "confirm" else "emit_cancelled"


async def _commit_card(
    card: HitlAlertCard | HitlDraftCard,
    state: HitlGraphState,
    deps: HitlRuntimeDeps,
) -> tuple[HitlAlertCard | HitlDraftCard, str]:
    if card.kind == "hitl_alert":
        edits = HitlAlertEdits.model_validate(state["alert_edits"]) if state.get("alert_edits") else None
        saved = await commit_price_alert(card=card, edits=edits, db=deps.db, scanner=deps.scanner)
        side = "above" if saved.direction == "crosses_above" else "below"
        return saved, f"Created local price alert #{saved.saved_rule_id} for {saved.symbol} crossing {side} ${saved.price:.2f}."
    edits = HitlDraftEdits.model_validate(state["draft_edits"]) if state.get("draft_edits") else None
    saved = await commit_plan_draft(card=card, edits=edits, db=deps.db, adapter=deps.adapter)
    return saved, f"Saved local draft plan for {saved.symbol} ({saved.quantity} shares). Nothing was sent to IBKR."


def _make_execute_node(deps: HitlRuntimeDeps):
    async def execute_confirmed_action(state: HitlGraphState) -> HitlGraphState:
        card = _deserialize_card(state["card"])
        running = build_tool_progress(1, state["tool_name"], card.symbol, "running")
        if running is not None:
            _emit(AgentStreamChunk(type="progress", id=running.id, progress=running.model_copy(update={"label": f"Saving {card.symbol}…"})))
        try:
            saved, summary = await _commit_card(card, state, deps)
        except ValueError as exc:
            next_id = uuid4().hex
            retry_card = card.model_copy(update={"state": "pending_confirm", "interrupt_id": next_id, "error_message": str(exc)})
            _emit(AgentStreamChunk(type="card", id=retry_card.id, card=retry_card))
            return {"card": retry_card.model_dump(mode="json"), "interrupt_id": next_id, "outcome": "pending", "summary": str(exc)}
        done = build_tool_progress(1, state["tool_name"], card.symbol, "done")
        _emit(AgentStreamChunk(type="card", id=saved.id, card=saved))
        if done is not None:
            _emit(AgentStreamChunk(type="progress", id=done.id, progress=done))
        _emit(AgentStreamChunk(type="delta", delta=summary))
        return {"card": saved.model_dump(mode="json"), "interrupt_id": None, "outcome": "confirmed", "summary": summary}

    return execute_confirmed_action


def _route_after_execute(state: HitlGraphState) -> str:
    return "await_confirmation" if state.get("outcome") == "pending" else END


async def _emit_cancelled(state: HitlGraphState) -> HitlGraphState:
    card = _deserialize_card(state["card"]).model_copy(update={"state": "cancelled", "interrupt_id": None, "error_message": None})
    summary = f"Cancelled {card.symbol} proposal. Nothing was saved."
    _emit(AgentStreamChunk(type="card", id=card.id, card=card))
    _emit(AgentStreamChunk(type="delta", delta=summary))
    return {"card": card.model_dump(mode="json"), "interrupt_id": None, "outcome": "cancelled", "summary": summary}


def build_hitl_graph(checkpointer: Any, deps: HitlRuntimeDeps):
    builder = StateGraph(HitlGraphState)
    builder.add_node("prepare_proposal", _make_prepare_node(deps))
    builder.add_node("await_confirmation", _await_confirmation)
    builder.add_node("execute_confirmed_action", _make_execute_node(deps))
    builder.add_node("emit_cancelled", _emit_cancelled)
    builder.add_edge(START, "prepare_proposal")
    builder.add_conditional_edges("prepare_proposal", _route_after_prepare, {"await_confirmation": "await_confirmation", END: END})
    builder.add_conditional_edges("await_confirmation", _route_after_decision, {"execute_confirmed_action": "execute_confirmed_action", "emit_cancelled": "emit_cancelled"})
    builder.add_conditional_edges("execute_confirmed_action", _route_after_execute, {"await_confirmation": "await_confirmation", END: END})
    builder.add_edge("emit_cancelled", END)
    return builder.compile(checkpointer=checkpointer)


def _hitl_deps(state: Any, db: Any) -> HitlRuntimeDeps:
    return HitlRuntimeDeps(
        reads=getattr(state, "agent_market", None),
        db=db,
        adapter=getattr(state, "tws_adapter", None),
        scanner=getattr(state, "scanner", None),
    )


async def stream_hitl_proposal(
    *,
    state: Any,
    db: Any,
    tool_name: HitlToolName,
    raw_args: str,
    thread_id: str | None = None,
):
    saver = await ensure_checkpoint_saver(state)
    graph = build_hitl_graph(saver, _hitl_deps(state, db))
    tid = thread_id or uuid4().hex
    symbol = parse_tool_symbol(raw_args)
    initial: HitlGraphState = {
        "tool_name": tool_name,
        "raw_args": raw_args,
        "card_id": f"card-hitl-{tool_name}-{symbol}-{uuid4().hex[:8]}",
        "thread_id": tid,
    }
    config = {"configurable": {"thread_id": tid}}
    interrupted = False
    async for mode, chunk in graph.astream(initial, config=config, stream_mode=["custom", "updates"]):
        if mode == "custom" and isinstance(chunk, AgentStreamChunk):
            yield chunk
        elif mode == "updates" and isinstance(chunk, dict) and "__interrupt__" in chunk:
            interrupted = True
    snap = await graph.aget_state(config)
    values = snap.values or {}
    summary = str(values.get("summary") or "Review the proposal above.")
    if interrupted:
        yield AgentStreamChunk(type="done", reply=AgentReply(
            status="awaiting_confirmation", content=summary, thread_id=tid, interrupt_id=values.get("interrupt_id"),
        ))
        return
    yield AgentStreamChunk(type="done", reply=AgentReply(status="unavailable", content=summary, thread_id=tid))


async def stream_hitl_resume(*, state: Any, db: Any, request: HitlResumeRequest):
    async with checkpoint_thread_lock(state, request.thread_id):
        saver = await ensure_checkpoint_saver(state)
        graph = build_hitl_graph(saver, _hitl_deps(state, db))
        config = {"configurable": {"thread_id": request.thread_id}}
        snap = await graph.aget_state(config)
        values = snap.values or {}
        if not snap.interrupts or values.get("interrupt_id") != request.interrupt_id:
            yield AgentStreamChunk(type="done", reply=AgentReply(
                status="unavailable",
                content="This confirmation expired or was already completed. Nothing was saved.",
                thread_id=request.thread_id,
            ))
            return
        resume_payload = {
            "decision": request.decision,
            "alert_edits": request.alert_edits.model_dump(exclude_none=True) if request.alert_edits else None,
            "draft_edits": request.draft_edits.model_dump(exclude_none=True) if request.draft_edits else None,
        }
        interrupted = False
        async for mode, chunk in graph.astream(Command(resume=resume_payload), config=config, stream_mode=["custom", "updates"]):
            if mode == "custom" and isinstance(chunk, AgentStreamChunk):
                yield chunk
            elif mode == "updates" and isinstance(chunk, dict) and "__interrupt__" in chunk:
                interrupted = True
        final_values = (await graph.aget_state(config)).values or {}
        summary = str(final_values.get("summary") or "Completed.")
        status: Literal["awaiting_confirmation", "answered"] = "awaiting_confirmation" if interrupted else "answered"
        yield AgentStreamChunk(type="done", reply=AgentReply(
            status=status, content=summary, thread_id=request.thread_id, interrupt_id=final_values.get("interrupt_id"),
        ))
