"""Standalone LangGraph retrieve -> grade -> cite workflow for Orbit local RAG."""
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

from domain.agent_inline_cards import build_tool_progress
from domain.rag_ranking import build_citation_items, grade_candidates
from models.agent_rag import (
    RagCitationsCard,
    RagQueryInput,
    RagVectorBackend,
)
from models.agent_runtime import AgentStreamChunk, ProviderId
from services.rag_embeddings import RagEmbeddingClient
from services.rag_indexer import RagLazyIndexer
from services.rag_store import RagStore, ensure_rag_store


@dataclass(frozen=True)
class RagRuntimeDeps:
    db: Any
    store: RagStore
    indexer: RagLazyIndexer
    embeddings: RagEmbeddingClient
    provider: ProviderId | None = None
    key: str | None = None
    include_usd: bool = False


class RagGraphState(TypedDict, total=False):
    index: int
    card_id: str
    memory_level: int
    query_input: dict[str, Any]
    backend: RagVectorBackend
    candidates: list[dict[str, Any]]
    graded: list[dict[str, Any]]
    card: dict[str, Any]
    model_payload: dict[str, Any]


def _emit(chunk: AgentStreamChunk) -> None:
    writer = get_stream_writer()
    writer(chunk)


def parse_rag_query_args(raw_args: str) -> RagQueryInput | None:
    """Safely parse `search_trading_memory` JSON tool arguments."""
    try:
        parsed = json.loads(raw_args)
    except (TypeError, ValueError):
        return None
    if not isinstance(parsed, dict):
        return None
    query = str(parsed.get("query") or "").strip()
    if not query:
        return None
    raw_kinds = parsed.get("source_kinds")
    kinds = [k for k in raw_kinds if k in {"trade", "debrief", "playbook"}] if isinstance(raw_kinds, list) else None
    symbol = str(parsed.get("symbol") or "").strip().upper() or None
    playbook = str(parsed.get("playbook_id") or "").strip().lower() or None
    raw_limit = parsed.get("limit")
    limit = raw_limit if isinstance(raw_limit, int) and 1 <= raw_limit <= 8 else 5
    return RagQueryInput(query=query, source_kinds=kinds or None, symbol=symbol, playbook_id=playbook, limit=limit)


def _make_retrieve_node(deps: RagRuntimeDeps):
    async def retrieve_node(state: RagGraphState) -> RagGraphState:
        idx = int(state.get("index", 0))
        running = build_tool_progress(idx, "search_trading_memory", "UNKNOWN", "running")
        if running is not None:
            _emit(AgentStreamChunk(type="progress", id=running.id, progress=running))
        if int(state.get("memory_level", 0)) == 0:
            return {"candidates": [], "backend": "fts_only"}
        q = RagQueryInput.model_validate(state["query_input"])
        await deps.indexer.sync_if_needed(
            deps.db,
            include_usd=deps.include_usd,
            allow_embeddings=True,
            provider=deps.provider,
            key=deps.key,
        )
        query_vec: list[float] | None = None
        if deps.provider and deps.key:
            embedded = await deps.embeddings.embed_texts([q.query], provider=deps.provider, key=deps.key)
            if embedded:
                query_vec = embedded[0]
        candidates, backend = await deps.store.search(
            query=q.query,
            query_vector=query_vec,
            source_kinds=q.source_kinds,
            symbol=q.symbol,
            playbook_id=q.playbook_id,
            limit=max(q.limit * 2, 8),
        )
        return {"candidates": candidates, "backend": backend}

    return retrieve_node


async def _grade_node(state: RagGraphState) -> RagGraphState:
    if int(state.get("memory_level", 0)) == 0:
        return {"graded": []}
    q = RagQueryInput.model_validate(state["query_input"])
    graded = grade_candidates(q.query, state.get("candidates") or [], limit=q.limit)
    return {"graded": graded}


async def _cite_node(state: RagGraphState) -> RagGraphState:
    idx = int(state.get("index", 0))
    q = RagQueryInput.model_validate(state["query_input"])
    backend: RagVectorBackend = state.get("backend") or "fts_only"
    if int(state.get("memory_level", 0)) == 0:
        card = RagCitationsCard(
            id=state["card_id"],
            query=q.query,
            status="unavailable",
            backend="fts_only",
            citations=[],
            note="Private memory mode is enabled. Switch to Level 1 or 2 in Agent Settings to search trading memory.",
        )
        payload: dict[str, Any] = {"status": "unavailable", "reason": "private_memory_mode", "citations": []}
    else:
        citations = build_citation_items(state.get("graded") or [])
        status: Literal["available", "partial", "unavailable"] = "available" if citations else "unavailable"
        note = None if citations else "No matching trade notes, debriefs, or playbook records found."
        card = RagCitationsCard(
            id=state["card_id"],
            query=q.query,
            status=status,
            backend=backend,
            citations=citations,
            note=note,
        )
        payload = {
            "status": status,
            "query": q.query,
            "citations": [
                {
                    "ref": c.ref,
                    "source_kind": c.source_kind,
                    "title": c.title,
                    "symbol": c.symbol,
                    "as_of": c.as_of,
                    "excerpt": c.excerpt,
                }
                for c in citations
            ],
            "instruction": "Cite supporting facts inline using [1], [2], etc. matching the ref numbers above.",
        }
    _emit(AgentStreamChunk(type="card", id=card.id, card=card))
    done = build_tool_progress(idx, "search_trading_memory", "UNKNOWN", "done")
    if done is not None:
        _emit(AgentStreamChunk(type="progress", id=done.id, progress=done))
    return {"card": card.model_dump(mode="json"), "model_payload": payload}


def build_rag_graph(deps: RagRuntimeDeps):
    builder = StateGraph(RagGraphState)
    builder.add_node("retrieve", _make_retrieve_node(deps))
    builder.add_node("grade", _grade_node)
    builder.add_node("cite", _cite_node)
    builder.add_edge(START, "retrieve")
    builder.add_edge("retrieve", "grade")
    builder.add_edge("grade", "cite")
    builder.add_edge("cite", END)
    return builder.compile()


async def _rag_deps(
    state: Any,
    db: Any,
    *,
    provider: ProviderId | None,
    key: str | None,
    include_usd: bool,
) -> RagRuntimeDeps:
    store = await ensure_rag_store(state)
    embeddings = getattr(state, "rag_embeddings", None)
    if embeddings is None:
        embeddings = RagEmbeddingClient()
        state.rag_embeddings = embeddings
    indexer = getattr(state, "rag_indexer", None)
    if indexer is None:
        indexer = RagLazyIndexer(store, embeddings)
        state.rag_indexer = indexer
    return RagRuntimeDeps(
        db=db, store=store, indexer=indexer, embeddings=embeddings,
        provider=provider, key=key, include_usd=include_usd,
    )


async def stream_rag_search(
    *,
    state: Any,
    db: Any,
    raw_args: str,
    memory_level: int,
    index: int,
    provider: ProviderId | None = None,
    key: str | None = None,
    include_usd: bool = False,
):
    """Run retrieve -> grade -> cite and yield `(kind, value)` stream chunks plus final tool payload."""
    query_input = parse_rag_query_args(raw_args)
    if query_input is None:
        yield ("result", {"status": "unavailable", "citations": []})
        return
    deps = await _rag_deps(state, db, provider=provider, key=key, include_usd=include_usd)
    graph = build_rag_graph(deps)
    initial: RagGraphState = {
        "index": index,
        "card_id": f"card-{index}-rag-{uuid4().hex[:8]}",
        "memory_level": memory_level,
        "query_input": query_input.model_dump(mode="json"),
    }
    final_payload: dict[str, Any] = {"status": "unavailable", "citations": []}
    async for mode, chunk in graph.astream(initial, stream_mode=["custom", "updates"]):
        if mode == "custom" and isinstance(chunk, AgentStreamChunk):
            yield ("chunk", chunk)
        elif mode == "updates" and isinstance(chunk, dict):
            cite_update = chunk.get("cite")
            if isinstance(cite_update, dict) and isinstance(cite_update.get("model_payload"), dict):
                final_payload = cite_update["model_payload"]
    yield ("result", final_payload)
