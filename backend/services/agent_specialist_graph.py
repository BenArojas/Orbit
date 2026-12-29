"""Standalone LangGraph parallel fan-out / defer=True join specialist investigation graph."""
from __future__ import annotations

import operator
import os
from typing import Annotated, Any, TypedDict
from uuid import uuid4

# Enforce local-only execution before importing LangGraph.
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from domain.agent_specialists import (
    build_specialist_card,
    build_specialist_model_payload,
    parse_specialist_args,
    select_specialists,
)
from models.agent_inline_cards import AgentStreamProgress
from models.agent_rag import RagCitationItem
from models.agent_runtime import AgentStreamChunk, ProviderId
from models.agent_specialists import (
    SpecialistId,
    SpecialistQueryInput,
    SpecialistSection,
)
from services.agent_specialist_workers import (
    SpecialistRuntimeDeps,
    run_catalyst_specialist,
    run_memory_specialist,
    run_playbook_specialist,
    run_portfolio_risk_specialist,
)

_WORKER_LABELS: dict[SpecialistId, tuple[str, str]] = {
    "playbooks": ("Checking", "playbooks"),
    "catalysts": ("Checking", "catalysts"),
    "portfolio_risk": ("Checking", "portfolio risk"),
    "memory": ("Searching", "trade memory"),
}


class SpecialistGraphState(TypedDict, total=False):
    index: int
    card_id: str
    query_input: dict[str, Any]
    sections: Annotated[list[dict[str, Any]], operator.add]
    citations: Annotated[list[dict[str, Any]], operator.add]
    as_of_values: Annotated[list[str], operator.add]
    card: dict[str, Any]
    model_payload: dict[str, Any]


class SpecialistWorkerInput(TypedDict):
    index: int
    specialist: SpecialistId
    query_input: dict[str, Any]


def _emit(chunk: AgentStreamChunk) -> None:
    writer = get_stream_writer()
    writer(chunk)


def _emit_worker_progress(
    index: int,
    specialist: SpecialistId,
    symbol: str,
    state: str,
) -> None:
    verb, noun = _WORKER_LABELS[specialist]
    done_verb = "Checked" if verb == "Checking" else "Searched"
    label = f"{verb if state == 'running' else done_verb} {symbol} {noun}"
    prog = AgentStreamProgress(
        id=f"progress-{index}-spec-{specialist}",
        tool="run_specialist_investigation",
        symbol=symbol,
        label=label,
        state="running" if state == "running" else "done",
    )
    _emit(AgentStreamChunk(type="progress", id=prog.id, progress=prog))


def _dispatch_workers(state: SpecialistGraphState) -> list[Send]:
    query = SpecialistQueryInput.model_validate(state["query_input"])
    specialists = select_specialists(query.focus)
    return [
        Send(
            "specialist_worker",
            {
                "index": int(state.get("index", 0)),
                "specialist": spec,
                "query_input": state["query_input"],
            },
        )
        for spec in specialists
    ]


def _make_worker_node(deps: SpecialistRuntimeDeps):
    async def specialist_worker(worker_in: SpecialistWorkerInput) -> dict[str, Any]:
        idx = int(worker_in["index"])
        spec: SpecialistId = worker_in["specialist"]
        query = SpecialistQueryInput.model_validate(worker_in["query_input"])
        _emit_worker_progress(idx, spec, query.symbol, "running")
        citations: list[dict[str, Any]] = []
        as_of_values: list[str] = []
        if spec == "playbooks":
            section, as_of = await run_playbook_specialist(deps, query)
            if as_of:
                as_of_values.append(as_of)
        elif spec == "catalysts":
            section, as_of = await run_catalyst_specialist(deps, query)
            if as_of:
                as_of_values.append(as_of)
        elif spec == "portfolio_risk":
            section = await run_portfolio_risk_specialist(deps, query)
        else:
            section, cits = await run_memory_specialist(deps, query)
            citations = [c.model_dump(mode="json") for c in cits]
        _emit_worker_progress(idx, spec, query.symbol, "done")
        return {
            "sections": [section.model_dump(mode="json")],
            "citations": citations,
            "as_of_values": as_of_values,
        }

    return specialist_worker


def _make_synthesize_node(deps: SpecialistRuntimeDeps):
    async def synthesize_node(state: SpecialistGraphState) -> dict[str, Any]:
        query = SpecialistQueryInput.model_validate(state["query_input"])
        sections = [SpecialistSection.model_validate(item) for item in (state.get("sections") or [])]
        citations = [RagCitationItem.model_validate(item) for item in (state.get("citations") or [])]
        as_of_list = state.get("as_of_values") or []
        card = build_specialist_card(
            card_id=state["card_id"],
            query=query,
            sections=sections,
            citations=citations,
            shared_positions=deps.share_positions,
            used_memory=deps.memory_level > 0,
            as_of=as_of_list[0] if as_of_list else None,
        )
        _emit(AgentStreamChunk(type="card", id=card.id, card=card))
        return {
            "card": card.model_dump(mode="json"),
            "model_payload": build_specialist_model_payload(card),
        }

    return synthesize_node


def build_specialist_graph(deps: SpecialistRuntimeDeps):
    """Compile the parallel `Send` fan-out -> `defer=True` join LangGraph."""
    builder = StateGraph(SpecialistGraphState)
    builder.add_node("specialist_worker", _make_worker_node(deps))
    builder.add_node("synthesize", _make_synthesize_node(deps), defer=True)
    builder.add_conditional_edges(START, _dispatch_workers, ["specialist_worker"])
    builder.add_edge("specialist_worker", "synthesize")
    builder.add_edge("synthesize", END)
    return builder.compile()


def _initial_specialist_state(index: int, query: SpecialistQueryInput) -> SpecialistGraphState:
    return {
        "index": index,
        "card_id": f"card-{index}-spec-{uuid4().hex[:8]}",
        "query_input": query.model_dump(mode="json"),
        "sections": [],
        "citations": [],
        "as_of_values": [],
    }


async def stream_specialist_investigation(
    *,
    state: Any,
    db: Any,
    mcp: Any,
    raw_args: str,
    share_positions: bool,
    memory_level: int,
    index: int,
    provider: ProviderId | None = None,
    key: str | None = None,
):
    """Run parallel specialist checks and yield `(kind, value)` stream chunks plus final payload."""
    query = parse_specialist_args(raw_args)
    if query is None:
        yield ("result", {"status": "unavailable", "reason": "invalid_symbol"})
        return
    deps = SpecialistRuntimeDeps(
        state=state, db=db, mcp=mcp, share_positions=share_positions,
        memory_level=memory_level, provider=provider, key=key,
    )
    graph = build_specialist_graph(deps)
    final_payload: dict[str, Any] = {"status": "unavailable"}
    async for mode, chunk in graph.astream(
        _initial_specialist_state(index, query), stream_mode=["custom", "updates"],
    ):
        if mode == "custom" and isinstance(chunk, AgentStreamChunk):
            yield ("chunk", chunk)
        elif mode == "updates" and isinstance(chunk, dict):
            synth = chunk.get("synthesize")
            if isinstance(synth, dict) and isinstance(synth.get("model_payload"), dict):
                final_payload = synth["model_payload"]
    yield ("result", final_payload)
