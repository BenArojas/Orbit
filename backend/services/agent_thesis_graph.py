"""Standalone multi-stage LangGraph workflow for Conversational Thesis-to-Plan Builder."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Literal, TypedDict
from uuid import uuid4

os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from domain.agent_inline_cards import build_tool_progress
from models.agent_hitl import HitlResumeRequest
from models.agent_runtime import AgentReply, AgentStreamChunk
from models.agent_thesis_builder import ThesisAlternativeName, ThesisBuilderCard
from services.agent_checkpoint_store import checkpoint_thread_lock, ensure_checkpoint_saver
from services.agent_thesis_builder_actions import (
    build_thesis_alternatives_card,
    parse_conversational_thesis,
    save_selected_thesis_drafts,
)


@dataclass(frozen=True)
class ThesisRuntimeDeps:
    state: Any
    reads: Any
    db: Any
    adapter: Any
    connection: Any = None


class ThesisGraphState(TypedDict, total=False):
    raw_args: str
    card_id: str
    thread_id: str
    interrupt_id: str | None
    stage: Literal["needs_input", "build", "select_alternatives", "save", "confirmed", "cancelled"]
    card: dict[str, Any]
    drafts_by_name: dict[str, dict[str, Any]]
    selected_alternatives: list[ThesisAlternativeName]
    summary: str


def _emit(chunk: AgentStreamChunk) -> None:
    writer = get_stream_writer()
    writer(chunk)


def _emit_progress(index: int, symbol: str | None, state: Literal["running", "done"], label: str | None = None) -> None:
    prog = build_tool_progress(index, "start_thesis_builder", symbol or "UNKNOWN", state)
    if prog is None:
        return
    if label:
        prog = prog.model_copy(update={"label": label})
    _emit(AgentStreamChunk(type="progress", id=prog.id, progress=prog))


def _parse_args(raw_args: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw_args)
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}


def _make_parse_node(deps: ThesisRuntimeDeps):
    async def parse_thesis(state: ThesisGraphState) -> ThesisGraphState:
        args = _parse_args(state["raw_args"])
        symbol_hint = str(args.get("symbol") or "").strip().upper() or None
        _emit_progress(0, symbol_hint, "running", "Analyzing thesis notes…")
        card, is_complete = await parse_conversational_thesis(
            card_id=state["card_id"],
            thread_id=state["thread_id"],
            notes=str(args.get("notes") or ""),
            symbol=symbol_hint,
            horizon=args.get("horizon"),
            risk_budget=args.get("risk_budget"),
            state=deps.state,
            db=deps.db,
            connection=deps.connection,
        )
        if is_complete:
            return {"card": card.model_dump(mode="json"), "stage": "build", "interrupt_id": None}
        interrupt_id = uuid4().hex
        pending = card.model_copy(update={"state": "needs_input", "interrupt_id": interrupt_id})
        _emit(AgentStreamChunk(type="card", id=pending.id, card=pending))
        _emit_progress(0, pending.symbol, "done")
        return {
            "card": pending.model_dump(mode="json"),
            "interrupt_id": interrupt_id,
            "stage": "needs_input",
            "summary": "Add the missing ticker, hold length, or risk budget above to build three alternatives.",
        }

    return parse_thesis


def _route_after_parse(state: ThesisGraphState) -> str:
    return "build_alternatives" if state.get("stage") == "build" else "await_thesis_input"


async def _await_thesis_input(state: ThesisGraphState) -> ThesisGraphState:
    resume = interrupt({
        "stage": "needs_input",
        "interrupt_id": state.get("interrupt_id"),
        "card_id": state["card_id"],
    })
    if not isinstance(resume, dict) or resume.get("decision") != "confirm":
        return {"stage": "cancelled"}
    edits = resume.get("thesis_edits") or {}
    card = ThesisBuilderCard.model_validate(state["card"])
    updates: dict[str, Any] = {"error_message": None}
    if edits.get("symbol"):
        updates["symbol"] = str(edits["symbol"]).strip().upper()
    if edits.get("horizon") in {"intraday", "swing"}:
        updates["horizon"] = edits["horizon"]
    if edits.get("risk_budget") is not None:
        updates["risk_budget"] = str(edits["risk_budget"]).strip()
    updated = card.model_copy(update=updates)
    return {"card": updated.model_dump(mode="json"), "stage": "build"}


def _route_after_input(state: ThesisGraphState) -> str:
    return "build_alternatives" if state.get("stage") == "build" else "emit_cancelled"


def _make_build_node(deps: ThesisRuntimeDeps):
    async def build_alternatives(state: ThesisGraphState) -> ThesisGraphState:
        card = ThesisBuilderCard.model_validate(state["card"])
        sym = card.symbol or "UNKNOWN"
        _emit_progress(1, sym, "running", f"Sizing {sym} alternatives…" if sym != "UNKNOWN" else "Sizing alternatives…")
        try:
            built, drafts_by_name = await build_thesis_alternatives_card(
                card=card, reads=deps.reads, db=deps.db, adapter=deps.adapter,
            )
        except ValueError as exc:
            next_id = uuid4().hex
            retry = card.model_copy(update={"state": "needs_input", "interrupt_id": next_id, "error_message": str(exc)})
            _emit(AgentStreamChunk(type="card", id=retry.id, card=retry))
            _emit_progress(1, sym, "done")
            return {"card": retry.model_dump(mode="json"), "interrupt_id": next_id, "stage": "needs_input", "summary": str(exc)}
        next_id = uuid4().hex
        ready = built.model_copy(update={"state": "select_alternatives", "interrupt_id": next_id, "error_message": None})
        _emit(AgentStreamChunk(type="card", id=ready.id, card=ready))
        _emit_progress(1, sym, "done")
        return {
            "card": ready.model_dump(mode="json"),
            "drafts_by_name": drafts_by_name,
            "interrupt_id": next_id,
            "stage": "select_alternatives",
            "summary": f"Review the {ready.symbol} alternatives above and choose which local draft(s) to save.",
        }

    return build_alternatives


def _route_after_build(state: ThesisGraphState) -> str:
    return "await_alternative_selection" if state.get("stage") == "select_alternatives" else "await_thesis_input"


async def _await_alternative_selection(state: ThesisGraphState) -> ThesisGraphState:
    resume = interrupt({
        "stage": "select_alternatives",
        "interrupt_id": state.get("interrupt_id"),
        "card_id": state["card_id"],
    })
    if not isinstance(resume, dict) or resume.get("decision") != "confirm":
        return {"stage": "cancelled"}
    edits = resume.get("thesis_edits") or {}
    if edits.get("action") == "revise_inputs":
        next_id = uuid4().hex
        card = ThesisBuilderCard.model_validate(state["card"]).model_copy(update={
            "state": "needs_input",
            "interrupt_id": next_id,
            "alternatives": [],
            "market": None,
            "error_message": None,
        })
        _emit(AgentStreamChunk(type="card", id=card.id, card=card))
        return {
            "card": card.model_dump(mode="json"),
            "drafts_by_name": {},
            "interrupt_id": next_id,
            "stage": "needs_input",
            "summary": "Update your ticker, hold length, or risk budget above.",
        }
    selected = list(edits.get("selected_alternatives") or [])
    return {"selected_alternatives": selected, "stage": "save"}


def _route_after_selection(state: ThesisGraphState) -> str:
    stage = state.get("stage")
    if stage == "save":
        return "save_selected_drafts"
    if stage == "needs_input":
        return "await_thesis_input"
    return "emit_cancelled"


def _make_save_node(deps: ThesisRuntimeDeps):
    async def save_selected_drafts(state: ThesisGraphState) -> ThesisGraphState:
        card = ThesisBuilderCard.model_validate(state["card"])
        _emit_progress(2, card.symbol, "running", f"Saving {card.symbol} drafts…")
        try:
            saved = await save_selected_thesis_drafts(
                card=card,
                drafts_by_name=state.get("drafts_by_name") or {},
                selected_names=state.get("selected_alternatives") or [],
                db=deps.db,
            )
        except ValueError as exc:
            next_id = uuid4().hex
            retry = card.model_copy(update={"state": "select_alternatives", "interrupt_id": next_id, "error_message": str(exc)})
            _emit(AgentStreamChunk(type="card", id=retry.id, card=retry))
            _emit_progress(2, card.symbol, "done")
            return {"card": retry.model_dump(mode="json"), "interrupt_id": next_id, "stage": "select_alternatives", "summary": str(exc)}
        names = ", ".join(saved.saved_names)
        count = len(saved.saved_plan_ids)
        summary = f"Saved {count} local draft{'s' if count != 1 else ''} for {saved.symbol} ({names}). Nothing was sent to IBKR."
        _emit(AgentStreamChunk(type="card", id=saved.id, card=saved))
        _emit_progress(2, saved.symbol, "done")
        _emit(AgentStreamChunk(type="delta", delta=summary))
        return {"card": saved.model_dump(mode="json"), "interrupt_id": None, "stage": "confirmed", "summary": summary}

    return save_selected_drafts


def _route_after_save(state: ThesisGraphState) -> str:
    return "await_alternative_selection" if state.get("stage") == "select_alternatives" else END


async def _emit_cancelled(state: ThesisGraphState) -> ThesisGraphState:
    card = ThesisBuilderCard.model_validate(state["card"]).model_copy(update={
        "state": "cancelled", "interrupt_id": None, "error_message": None,
    })
    label = f"{card.symbol} thesis" if card.symbol else "thesis"
    summary = f"Cancelled {label} builder. Nothing was saved."
    _emit(AgentStreamChunk(type="card", id=card.id, card=card))
    _emit(AgentStreamChunk(type="delta", delta=summary))
    return {"card": card.model_dump(mode="json"), "interrupt_id": None, "stage": "cancelled", "summary": summary}


def build_thesis_graph(checkpointer: Any, deps: ThesisRuntimeDeps):
    builder = StateGraph(ThesisGraphState)
    builder.add_node("parse_thesis", _make_parse_node(deps))
    builder.add_node("await_thesis_input", _await_thesis_input)
    builder.add_node("build_alternatives", _make_build_node(deps))
    builder.add_node("await_alternative_selection", _await_alternative_selection)
    builder.add_node("save_selected_drafts", _make_save_node(deps))
    builder.add_node("emit_cancelled", _emit_cancelled)
    builder.add_edge(START, "parse_thesis")
    builder.add_conditional_edges("parse_thesis", _route_after_parse, {"build_alternatives": "build_alternatives", "await_thesis_input": "await_thesis_input"})
    builder.add_conditional_edges("await_thesis_input", _route_after_input, {"build_alternatives": "build_alternatives", "emit_cancelled": "emit_cancelled"})
    builder.add_conditional_edges("build_alternatives", _route_after_build, {"await_alternative_selection": "await_alternative_selection", "await_thesis_input": "await_thesis_input"})
    builder.add_conditional_edges("await_alternative_selection", _route_after_selection, {"save_selected_drafts": "save_selected_drafts", "await_thesis_input": "await_thesis_input", "emit_cancelled": "emit_cancelled"})
    builder.add_conditional_edges("save_selected_drafts", _route_after_save, {"await_alternative_selection": "await_alternative_selection", END: END})
    builder.add_edge("emit_cancelled", END)
    return builder.compile(checkpointer=checkpointer)


def _thesis_deps(state: Any, db: Any, connection: Any = None) -> ThesisRuntimeDeps:
    return ThesisRuntimeDeps(
        state=state,
        reads=getattr(state, "agent_market", None),
        db=db,
        adapter=getattr(state, "tws_adapter", None),
        connection=connection,
    )


async def stream_thesis_builder(
    *,
    state: Any,
    db: Any,
    raw_args: str,
    thread_id: str | None = None,
    connection: Any = None,
):
    saver = await ensure_checkpoint_saver(state)
    graph = build_thesis_graph(saver, _thesis_deps(state, db, connection))
    tid = thread_id or uuid4().hex
    initial: ThesisGraphState = {
        "raw_args": raw_args,
        "card_id": f"card-thesis-{uuid4().hex[:8]}",
        "thread_id": tid,
    }
    config = {"configurable": {"thread_id": tid}}
    interrupted = False
    async for mode, chunk in graph.astream(initial, config=config, stream_mode=["custom", "updates"]):
        if mode == "custom" and isinstance(chunk, AgentStreamChunk):
            yield chunk
        elif mode == "updates" and isinstance(chunk, dict) and "__interrupt__" in chunk:
            interrupted = True
    values = (await graph.aget_state(config)).values or {}
    summary = str(values.get("summary") or "Review the thesis builder card above.")
    status: Literal["awaiting_confirmation", "unavailable"] = "awaiting_confirmation" if interrupted else "unavailable"
    yield AgentStreamChunk(type="done", reply=AgentReply(
        status=status, content=summary, thread_id=tid, interrupt_id=values.get("interrupt_id"),
    ))


async def stream_thesis_resume(*, state: Any, db: Any, request: HitlResumeRequest):
    async with checkpoint_thread_lock(state, request.thread_id):
        saver = await ensure_checkpoint_saver(state)
        graph = build_thesis_graph(saver, _thesis_deps(state, db))
        config = {"configurable": {"thread_id": request.thread_id}}
        snap = await graph.aget_state(config)
        values = snap.values or {}
        if not snap.interrupts or values.get("interrupt_id") != request.interrupt_id:
            yield AgentStreamChunk(type="done", reply=AgentReply(
                status="unavailable",
                content="This thesis step expired or was already completed. Nothing was saved.",
                thread_id=request.thread_id,
            ))
            return
        resume_payload = {
            "decision": request.decision,
            "thesis_edits": request.thesis_edits.model_dump(exclude_none=True) if request.thesis_edits else None,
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
