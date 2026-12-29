"""Standalone LangGraph NL-to-SQL workflow: generate_sql -> validate_and_execute -> render_card."""
from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, TypedDict
from uuid import uuid4

# Enforce local-only execution before importing LangGraph.
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from domain.agent_inline_cards import build_tool_progress
from domain.sql_guard import MAX_CARD_ROWS, SqlGuardError, infer_columns_and_chart
from models.agent_analytics import AnalyticsQueryInput, AnalyticsViewKind, ReviewAnalyticsCard
from models.agent_runtime import AgentStreamChunk, ProviderSelection
from services.agent_provider import ProviderUnavailable
from services.analytics_snapshot import ANALYTICS_SCHEMA_DOC, AnalyticsSnapshotStore
from services.analytics_sql_runner import SqlExecutionError, run_readonly_analytics_sql

_JSON_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


@dataclass(frozen=True)
class AnalyticsRuntimeDeps:
    db: Any
    snapshot: AnalyticsSnapshotStore
    provider: Any
    connection: ProviderSelection
    key: str
    include_usd: bool = False


class AnalyticsGraphState(TypedDict, total=False):
    index: int
    card_id: str
    memory_level: int
    question: str
    requested_view: AnalyticsViewKind | None
    preferred_view: AnalyticsViewKind | None
    attempt: int
    title: str
    raw_sql: str
    validated_sql: str | None
    error: str | None
    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    truncated: bool
    card: dict[str, Any]
    model_payload: dict[str, Any]


def _emit(chunk: AgentStreamChunk) -> None:
    writer = get_stream_writer()
    writer(chunk)


def parse_analytics_args(raw_args: str) -> AnalyticsQueryInput | None:
    """Safely parse `analyze_review_sql` tool JSON arguments."""
    try:
        parsed = json.loads(raw_args)
    except (TypeError, ValueError):
        return None
    if not isinstance(parsed, dict):
        return None
    question = str(parsed.get("question") or "").strip()
    if not question:
        return None
    view = parsed.get("preferred_view")
    preferred = view if view in {"table", "bar", "line"} else None
    return AnalyticsQueryInput(question=question, preferred_view=preferred)


def _parse_sql_generation(text: str, fallback_title: str) -> tuple[str, str, AnalyticsViewKind | None]:
    cleaned = _JSON_FENCE_RE.sub("", (text or "").strip()).strip()
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict) or not isinstance(parsed.get("sql"), str):
        raise ValueError("Model did not return a JSON object with a SQL string.")
    title = str(parsed.get("title") or fallback_title).strip()[:120] or fallback_title
    view = parsed.get("preferred_view")
    preferred: AnalyticsViewKind | None = view if view in {"table", "bar", "line"} else None
    return title, parsed["sql"].strip(), preferred


def _make_generate_node(deps: AnalyticsRuntimeDeps):
    async def generate_sql_node(state: AnalyticsGraphState) -> AnalyticsGraphState:
        attempt = int(state.get("attempt", 0)) + 1
        if attempt == 1:
            running = build_tool_progress(int(state.get("index", 0)), "analyze_review_sql", "UNKNOWN", "running")
            if running is not None:
                _emit(AgentStreamChunk(type="progress", id=running.id, progress=running))
        if int(state.get("memory_level", 0)) == 0:
            return {"attempt": attempt, "error": "Private memory mode is enabled. Switch to Level 1 or 2 in Agent Settings to query Review analytics."}
        usd_note = "USD columns are populated." if deps.include_usd else "USD columns are NULL; prefer realized_r and counts."
        retry_note = f"\nPrevious SQL failed validation/execution with: {state['error']}. Fix it." if state.get("error") else ""
        prompt = f"{ANALYTICS_SCHEMA_DOC}\n{usd_note}\nQuestion: {state['question']}{retry_note}"
        try:
            res = await deps.provider.run("review_sql", {"input": prompt}, key=deps.key, connection=deps.connection)
            title, sql, view = _parse_sql_generation(res.text, state["question"][:60])
        except (ProviderUnavailable, ValueError, KeyError, TypeError) as exc:
            return {"attempt": attempt, "error": f"Could not generate a safe Review SQL query ({type(exc).__name__})."}
        return {
            "attempt": attempt,
            "title": title,
            "raw_sql": sql,
            "preferred_view": state.get("requested_view") or view,
            "error": None,
        }

    return generate_sql_node


def _make_execute_node(deps: AnalyticsRuntimeDeps):
    async def execute_sql_node(state: AnalyticsGraphState) -> AnalyticsGraphState:
        if state.get("error"):
            return {}
        try:
            snap_path = await deps.snapshot.refresh_if_needed(deps.db, include_usd=deps.include_usd)
            result = await run_readonly_analytics_sql(snap_path, state.get("raw_sql") or "")
        except (SqlGuardError, SqlExecutionError) as exc:
            return {"error": str(exc), "validated_sql": None}
        return {
            "validated_sql": result.sql,
            "columns": result.columns,
            "rows": result.rows,
            "row_count": result.row_count,
            "truncated": result.truncated,
            "error": None,
        }

    return execute_sql_node


def _route_after_execute(state: AnalyticsGraphState) -> str:
    if state.get("error") and int(state.get("memory_level", 0)) > 0 and int(state.get("attempt", 0)) < 2:
        return "generate_sql"
    return "render_card"


async def _render_card_node(state: AnalyticsGraphState) -> AnalyticsGraphState:
    idx = int(state.get("index", 0))
    question = state["question"]
    title = state.get("title") or "Review Analytics"
    if state.get("error"):
        card = ReviewAnalyticsCard(
            id=state["card_id"],
            title=title,
            question=question,
            status="unavailable",
            view="table",
            note=state["error"],
        )
        payload: dict[str, Any] = {"status": "unavailable", "error": state["error"], "rows": []}
    else:
        all_rows = state.get("rows") or []
        shown_rows = all_rows[:MAX_CARD_ROWS]
        truncated = bool(state.get("truncated")) or len(all_rows) > MAX_CARD_ROWS
        cols, chart, view = infer_columns_and_chart(
            state.get("columns") or [],
            shown_rows,
            preferred_view=state.get("preferred_view"),
        )
        status: Literal["available", "partial", "unavailable"] = "available" if shown_rows else "unavailable"
        note = None if shown_rows else "Query ran cleanly but returned 0 matching rows."
        card = ReviewAnalyticsCard(
            id=state["card_id"],
            title=title,
            question=question,
            status=status,
            view=view,
            sql=state.get("validated_sql"),
            columns=cols,
            rows=shown_rows,
            chart=chart,
            row_count=int(state.get("row_count", len(all_rows))),
            truncated=truncated,
            note=note,
        )
        payload = {
            "status": status,
            "title": title,
            "sql": state.get("validated_sql"),
            "row_count": card.row_count,
            "columns": [c.key for c in cols],
            "rows": shown_rows[:20],
            "truncated": truncated,
        }
    _emit(AgentStreamChunk(type="card", id=card.id, card=card))
    done = build_tool_progress(idx, "analyze_review_sql", "UNKNOWN", "done")
    if done is not None:
        _emit(AgentStreamChunk(type="progress", id=done.id, progress=done))
    return {"card": card.model_dump(mode="json"), "model_payload": payload}


def build_analytics_graph(deps: AnalyticsRuntimeDeps):
    builder = StateGraph(AnalyticsGraphState)
    builder.add_node("generate_sql", _make_generate_node(deps))
    builder.add_node("execute_sql", _make_execute_node(deps))
    builder.add_node("render_card", _render_card_node)
    builder.add_edge(START, "generate_sql")
    builder.add_edge("generate_sql", "execute_sql")
    builder.add_conditional_edges("execute_sql", _route_after_execute, {"generate_sql": "generate_sql", "render_card": "render_card"})
    builder.add_edge("render_card", END)
    return builder.compile()


def _ensure_snapshot_store(state: Any) -> AnalyticsSnapshotStore:
    store = getattr(state, "analytics_snapshot", None)
    if store is None:
        tmp = Path(tempfile.gettempdir()) / f"orbit_analytics_{uuid4().hex[:8]}.db"
        store = AnalyticsSnapshotStore(str(tmp))
        state.analytics_snapshot = store
    return store


async def stream_analytics_query(
    *,
    state: Any,
    db: Any,
    raw_args: str,
    memory_level: int,
    index: int,
    connection: ProviderSelection,
    key: str,
    include_usd: bool = False,
):
    """Run generate_sql -> validate_and_execute -> render_card and yield stream chunks + tool payload."""
    query_input = parse_analytics_args(raw_args)
    if query_input is None:
        yield ("result", {"status": "unavailable", "rows": []})
        return
    deps = AnalyticsRuntimeDeps(
        db=db,
        snapshot=_ensure_snapshot_store(state),
        provider=state.agent_provider,
        connection=connection,
        key=key,
        include_usd=include_usd,
    )
    graph = build_analytics_graph(deps)
    initial: AnalyticsGraphState = {
        "index": index,
        "card_id": f"card-{index}-analytics-{uuid4().hex[:8]}",
        "memory_level": memory_level,
        "question": query_input.question,
        "requested_view": query_input.preferred_view,
        "preferred_view": query_input.preferred_view,
        "attempt": 0,
    }
    final_payload: dict[str, Any] = {"status": "unavailable", "rows": []}
    async for mode, chunk in graph.astream(initial, stream_mode=["custom", "updates"]):
        if mode == "custom" and isinstance(chunk, AgentStreamChunk):
            yield ("chunk", chunk)
        elif mode == "updates" and isinstance(chunk, dict):
            rendered = chunk.get("render_card")
            if isinstance(rendered, dict) and isinstance(rendered.get("model_payload"), dict):
                final_payload = rendered["model_payload"]
    yield ("result", final_payload)
