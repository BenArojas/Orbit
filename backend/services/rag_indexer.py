"""Lazy-automatic incremental indexer syncing Orbit SQLite sources into RagStore."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from domain.rag_chunking import chunks_from_debriefs, chunks_from_playbooks, chunks_from_trades
from domain.trade_results import project_trades
from models.agent_rag import RagChunk
from models.agent_runtime import ProviderId
from services.rag_embeddings import RagEmbeddingClient
from services.rag_store import RagStore


async def _collect_source_chunks(db: Any, *, include_usd: bool) -> list[RagChunk]:
    chunks: list[RagChunk] = []
    if hasattr(db, "review_records"):
        records = await db.review_records()
        trades, _ = project_trades(records, datetime.now(timezone.utc))
        chunks.extend(chunks_from_trades(trades, include_usd=include_usd))
    if hasattr(db, "list_agent_debriefs"):
        debriefs = await db.list_agent_debriefs()
        chunks.extend(chunks_from_debriefs(debriefs, include_usd=include_usd))
    active_pb = await db.get_setting("orbit.engine.playbooks") if hasattr(db, "get_setting") else None
    presets = await db.list_playbook_presets() if hasattr(db, "list_playbook_presets") else []
    chunks.extend(chunks_from_playbooks(active_pb, presets))
    return chunks


class RagLazyIndexer:
    """Incrementally syncs local Orbit sources into RagStore only when DB writes occur."""

    def __init__(self, store: RagStore, embeddings: RagEmbeddingClient | None = None) -> None:
        self.store = store
        self.embeddings = embeddings or RagEmbeddingClient()
        self._last_sig: tuple[int, bool] | None = None
        self._last_embed_sig: tuple[int, bool, str] | None = None
        self._lock = asyncio.Lock()

    async def sync_if_needed(
        self,
        db: Any,
        *,
        include_usd: bool = False,
        allow_embeddings: bool = True,
        provider: ProviderId | None = None,
        key: str | None = None,
    ) -> int:
        """Sync changed chunks into RagStore and embed missing/changed chunks if allowed."""
        async with self._lock:
            write_seq = int(getattr(db, "_write_seq", -1))
            sig = (write_seq, include_usd)
            all_chunks: list[RagChunk] | None = None
            if write_seq < 0 or self._last_sig != sig:
                all_chunks = await _collect_source_chunks(db, include_usd=include_usd)
                await self.store.sync_chunks(all_chunks)
                self._last_sig = sig
                self._last_embed_sig = None
            if not allow_embeddings or not provider or not key:
                return 0
            embed_sig = (write_seq, include_usd, provider)
            if write_seq >= 0 and self._last_embed_sig == embed_sig:
                return 0
            embedded = await self.store.embedded_hashes()
            candidates = all_chunks if all_chunks is not None else await _collect_source_chunks(db, include_usd=include_usd)
            missing = [c for c in candidates if embedded.get(c.chunk_id) != c.content_hash]
            if not missing:
                self._last_embed_sig = embed_sig
                return 0
            texts = [f"{c.title}\n{c.content}" for c in missing]
            vectors = await self.embeddings.embed_texts(texts, provider=provider, key=key)
            if not vectors:
                return 0
            payload = [(c.chunk_id, c.content_hash, vec) for c, vec in zip(missing, vectors)]
            await self.store.upsert_embeddings(payload)
            self._last_embed_sig = embed_sig
            return len(payload)
