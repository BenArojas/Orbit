"""Async specialist worker runners for LangGraph parallel investigation."""
from __future__ import annotations

import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx

from domain.agent_behavioral_memory import behavioral_coaching_checks
from domain.agent_specialists import (
    score_catalyst_section,
    score_memory_section,
    score_playbook_section,
    score_portfolio_risk_section,
)
from domain.rag_ranking import build_citation_items, grade_candidates
from exceptions import ParallaxError
from models.agent_rag import RagCitationItem
from models.agent_runtime import ProviderId
from models.agent_specialists import SpecialistQueryInput, SpecialistSection
from services.agent_coaching import _current_posture, _safe_holdings
from services.agent_memory import behavioral_memory_preview
from services.rag_embeddings import RagEmbeddingClient
from services.rag_indexer import RagLazyIndexer
from services.rag_store import ensure_rag_store


def _recoverable_worker_errors() -> tuple[type[BaseException], ...]:
    base: tuple[type[BaseException], ...] = (
        ParallaxError,
        sqlite3.Error,
        httpx.HTTPError,
        RuntimeError,
        ValueError,
        TypeError,
        KeyError,
        LookupError,
        TimeoutError,
        OSError,
    )
    fastmcp_exc = sys.modules.get("fastmcp.exceptions")
    err_cls = getattr(fastmcp_exc, "FastMCPError", None)
    return (*base, err_cls) if isinstance(err_cls, type) else base


@dataclass(frozen=True)
class SpecialistRuntimeDeps:
    """Explicit runtime dependencies injected into specialist graph workers."""

    state: Any
    db: Any
    mcp: Any
    share_positions: bool
    memory_level: int
    provider: ProviderId | None = None
    key: str | None = None


async def _resolve_conid(deps: SpecialistRuntimeDeps, symbol: str) -> int | None:
    if hasattr(deps.db, "get_cached_conid"):
        try:
            cached = await deps.db.get_cached_conid(symbol, "STK")
            raw_cid = cached.get("conid") if isinstance(cached, dict) else cached
            if isinstance(raw_cid, int) and raw_cid > 0:
                return raw_cid
        except _recoverable_worker_errors():
            pass
    product_data = getattr(deps.state, "product_data", None)
    if product_data is not None and hasattr(product_data, "get_conid"):
        try:
            cid = await product_data.get_conid(symbol, sec_type="STK")
            if isinstance(cid, int) and cid > 0:
                return cid
        except _recoverable_worker_errors():
            return None
    return None


async def run_playbook_specialist(
    deps: SpecialistRuntimeDeps,
    query: SpecialistQueryInput,
) -> tuple[SpecialistSection, str | None]:
    """Run completed-bar playbook evaluation for the target symbol."""
    payload: dict[str, Any] | None = None
    try:
        if deps.mcp is not None and hasattr(deps.mcp, "call"):
            payload = await deps.mcp.call(
                "playbook_evaluation",
                {"symbol": query.symbol, "playbook_id": query.playbook_id},
            )
        elif deps.mcp is not None and hasattr(deps.mcp, "playbook_evaluation"):
            payload = await deps.mcp.playbook_evaluation(query.symbol, query.playbook_id)
    except _recoverable_worker_errors():
        payload = None
    as_of = str(payload.get("daily_as_of")) if isinstance(payload, dict) and payload.get("daily_as_of") else None
    return score_playbook_section(payload), as_of


def _normalize_cached_catalyst(cached: dict[str, Any]) -> dict[str, Any]:
    out = dict(cached)
    payload = cached.get("payload")
    if isinstance(payload, dict):
        for key in ("recent_news_count_24h", "latest_headline", "has_orb_catalyst", "as_of"):
            if key not in out and key in payload:
                out[key] = payload[key]
    earn = out.get("earnings_date")
    if earn and "days_to_earnings" not in out:
        try:
            today = datetime.now(timezone.utc).date()
            out["days_to_earnings"] = (datetime.fromisoformat(str(earn)[:10]).date() - today).days
        except ValueError:
            pass
    out.setdefault("source", "calendar_cache")
    return out


async def run_catalyst_specialist(
    deps: SpecialistRuntimeDeps,
    query: SpecialistQueryInput,
) -> tuple[SpecialistSection, str | None]:
    """Fetch earnings, dividend, and 24h news catalysts for the target symbol."""
    snapshot_dict: dict[str, Any] | None = None
    try:
        conid = await _resolve_conid(deps, query.symbol)
        service = getattr(deps.state, "catalysts", None)
        if conid and service is not None and hasattr(service, "get_catalyst"):
            snap = await service.get_catalyst(conid, symbol=query.symbol)
            snapshot_dict = snap.model_dump(mode="json") if hasattr(snap, "model_dump") else dict(snap)
        elif conid and hasattr(deps.db, "get_cached_catalyst"):
            cached = await deps.db.get_cached_catalyst(conid)
            if isinstance(cached, dict):
                snapshot_dict = _normalize_cached_catalyst(cached)
    except _recoverable_worker_errors():
        snapshot_dict = None
    as_of = str(snapshot_dict.get("as_of")) if isinstance(snapshot_dict, dict) and snapshot_dict.get("as_of") else None
    return score_catalyst_section(snapshot_dict), as_of


async def run_portfolio_risk_specialist(
    deps: SpecialistRuntimeDeps,
    query: SpecialistQueryInput,
) -> SpecialistSection:
    """Check open-position overlap and concentration when position sharing is enabled."""
    if not deps.share_positions:
        return score_portfolio_risk_section(query.symbol, share_positions=False, positions=None)
    try:
        positions = _safe_holdings(getattr(deps.state, "tws_adapter", None))
    except _recoverable_worker_errors():
        positions = None
    return score_portfolio_risk_section(query.symbol, share_positions=True, positions=positions)


async def _search_memory_citations(
    deps: SpecialistRuntimeDeps,
    query: SpecialistQueryInput,
) -> list[RagCitationItem]:
    store = await ensure_rag_store(deps.state)
    embeddings = getattr(deps.state, "rag_embeddings", None) or RagEmbeddingClient()
    deps.state.rag_embeddings = embeddings
    indexer = getattr(deps.state, "rag_indexer", None) or RagLazyIndexer(store, embeddings)
    deps.state.rag_indexer = indexer
    await indexer.sync_if_needed(
        deps.db, include_usd=deps.share_positions, allow_embeddings=True,
        provider=deps.provider, key=deps.key,
    )
    q_text = f"{query.symbol} {query.playbook_id or ''} trade history debrief".strip()
    q_vec = None
    if deps.provider and deps.key:
        emb = await embeddings.embed_texts([q_text], provider=deps.provider, key=deps.key)
        if emb:
            q_vec = emb[0]
    candidates, _ = await store.search(
        query=q_text, query_vector=q_vec, symbol=query.symbol,
        playbook_id=query.playbook_id, limit=6,
    )
    return build_citation_items(grade_candidates(q_text, candidates, limit=3))


async def run_memory_specialist(
    deps: SpecialistRuntimeDeps,
    query: SpecialistQueryInput,
) -> tuple[SpecialistSection, list[RagCitationItem]]:
    """Search local RAG records and behavioral memory when memory sharing is enabled."""
    if deps.memory_level == 0:
        return score_memory_section(memory_level=0, citations=[], behavioral_checks=[]), []
    try:
        citations = await _search_memory_citations(deps, query)
    except _recoverable_worker_errors():
        citations = []
    try:
        behavioral = await behavioral_memory_preview(deps.db, deps.memory_level)
        checks = behavioral_coaching_checks(
            behavioral, query.playbook_id or "unclassified", _current_posture(deps.state),
        )
        behavioral_dicts = [c.model_dump() for c in checks]
    except _recoverable_worker_errors():
        behavioral_dicts = []
    section = score_memory_section(
        memory_level=deps.memory_level, citations=citations, behavioral_checks=behavioral_dicts,
    )
    return section, citations
