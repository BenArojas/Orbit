"""Pydantic v2 contracts for Orbit's local hybrid RAG over trading memory."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

RagSourceKind = Literal["trade", "debrief", "playbook"]
RagVectorBackend = Literal["sqlite_vec", "polars_blob", "fts_only"]
RagRelevance = Literal["high", "medium"]
RagCardStatus = Literal["available", "partial", "unavailable"]


class RagQueryInput(BaseModel):
    """Structured query parameters for `search_trading_memory`."""

    query: str = Field(min_length=1, max_length=500)
    source_kinds: list[RagSourceKind] | None = None
    symbol: str | None = None
    playbook_id: str | None = None
    limit: int = Field(default=5, ge=1, le=8)


class RagChunk(BaseModel):
    """Single indexable, redacted text chunk derived from local Orbit records."""

    chunk_id: str
    source_kind: RagSourceKind
    source_id: str
    title: str
    symbol: str | None = None
    playbook: str | None = None
    as_of: str | None = None
    content: str
    content_hash: str


class RagCitationTarget(BaseModel):
    """Typed navigation target for clicking a citation inside AgentDock."""

    kind: RagSourceKind
    source_id: str
    symbol: str | None = None
    session_date: str | None = None
    playbook_id: str | None = None


class RagCitationItem(BaseModel):
    """One verified, clickable citation attached to a `RagCitationsCard`."""

    ref: int = Field(ge=1)
    chunk_id: str
    source_kind: RagSourceKind
    title: str
    symbol: str | None = None
    as_of: str | None = None
    excerpt: str
    relevance: RagRelevance
    target: RagCitationTarget


class RagCitationsCard(BaseModel):
    """Inline AgentDock card listing grounded sources returned by local RAG."""

    kind: Literal["rag_citations"] = "rag_citations"
    id: str
    query: str
    status: RagCardStatus
    backend: RagVectorBackend
    citations: list[RagCitationItem] = Field(default_factory=list)
    note: str | None = None


class RagIndexStatus(BaseModel):
    """Read-only diagnostic summary of the local RAG index."""

    backend: RagVectorBackend
    documents_indexed: int
    chunks_indexed: int
    embeddings_ready: bool
    last_synced_at: str | None = None
