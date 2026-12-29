"""Dedicated SQLite WAL store for Orbit local RAG (FTS5 + sqlite-vec with Polars BLOB fallback)."""
from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import SQLITE_DB_PATH
from domain.rag_ranking import (
    build_fts_query,
    pack_vector_f32,
    polars_cosine_top_k,
    reciprocal_rank_fusion,
)
from models.agent_rag import RagChunk, RagIndexStatus, RagSourceKind, RagVectorBackend
from services.rag_embeddings import EMBEDDING_DIM

log = logging.getLogger("parallax.rag.store")


def default_rag_db_path() -> str:
    """Return a dedicated SQLite RAG index path sibling to Orbit's main DB."""
    override = os.getenv("AGENT_RAG_DB_PATH")
    if override:
        return override
    return str(Path(SQLITE_DB_PATH).with_name("agent_rag.db"))


def _try_load_sqlite_vec(conn: sqlite3.Connection) -> bool:
    """Probe whether `sqlite-vec` can load in the current runtime (handles frozen binaries)."""
    if not hasattr(conn, "enable_load_extension"):
        return False
    enabled = False
    try:
        import sqlite_vec

        conn.enable_load_extension(True)
        enabled = True
        sqlite_vec.load(conn)
        conn.enable_load_extension(False)
        enabled = False
        conn.execute("SELECT vec_version()").fetchone()
        return True
    except Exception as exc:  # noqa: BLE001
        log.info("sqlite-vec unavailable (%s); using Polars BLOB cosine fallback.", type(exc).__name__)
        return False
    finally:
        if enabled:
            try:
                conn.enable_load_extension(False)
            except sqlite3.Error:
                pass


class RagStore:
    """Async-safe local SQLite store owning FTS5 and vector search tables."""

    def __init__(self, db_path: str | None = None, *, dim: int = EMBEDDING_DIM, enable_vec: bool = True) -> None:
        self.db_path = db_path or default_rag_db_path()
        self.dim = dim
        self._enable_vec = enable_vec
        self._conn: sqlite3.Connection | None = None
        self._lock = asyncio.Lock()
        self._vec_loaded = False
        self._last_synced_at: str | None = None

    @property
    def vector_backend(self) -> RagVectorBackend:
        return "sqlite_vec" if self._vec_loaded else "polars_blob"

    async def open(self) -> None:
        async with self._lock:
            if self._conn is not None:
                return
            self._conn = await asyncio.to_thread(self._open_sync)

    def _open_sync(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        if self.db_path != ":memory:":
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=5000")
        self._vec_loaded = _try_load_sqlite_vec(conn) if self._enable_vec else False
        self._init_schema(conn)
        return conn

    def _init_schema(self, conn: sqlite3.Connection) -> None:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS rag_chunks (
                    chunk_id TEXT PRIMARY KEY,
                    source_kind TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    symbol TEXT,
                    playbook TEXT,
                    as_of TEXT,
                    content TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS rag_chunks_fts USING fts5(
                    chunk_id UNINDEXED,
                    title,
                    content,
                    symbol,
                    playbook,
                    tokenize='porter unicode61'
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS rag_vectors (
                    chunk_id TEXT PRIMARY KEY,
                    content_hash TEXT NOT NULL,
                    dim INTEGER NOT NULL,
                    embedding BLOB NOT NULL
                )
            """)
            if self._vec_loaded:
                conn.execute(f"""
                    CREATE VIRTUAL TABLE IF NOT EXISTS rag_vec0 USING vec0(
                        chunk_id TEXT PRIMARY KEY,
                        embedding float[{self.dim}] distance_metric=cosine
                    )
                """)

    async def close(self) -> None:
        async with self._lock:
            conn = self._conn
            self._conn = None
            if conn is not None:
                await asyncio.to_thread(conn.close)

    async def existing_hashes(self) -> dict[str, str]:
        await self.open()
        async with self._lock:
            return await asyncio.to_thread(self._existing_hashes_sync)

    def _existing_hashes_sync(self) -> dict[str, str]:
        assert self._conn is not None
        rows = self._conn.execute("SELECT chunk_id, content_hash FROM rag_chunks").fetchall()
        return {str(r["chunk_id"]): str(r["content_hash"]) for r in rows}

    async def embedded_hashes(self) -> dict[str, str]:
        await self.open()
        async with self._lock:
            return await asyncio.to_thread(self._embedded_hashes_sync)

    def _embedded_hashes_sync(self) -> dict[str, str]:
        assert self._conn is not None
        rows = self._conn.execute("SELECT chunk_id, content_hash FROM rag_vectors WHERE dim = ?", (self.dim,)).fetchall()
        return {str(r["chunk_id"]): str(r["content_hash"]) for r in rows}

    async def sync_chunks(self, chunks: list[RagChunk]) -> tuple[list[RagChunk], int]:
        """Upsert changed chunks and prune removed ones. Returns `(changed_chunks, removed_count)`."""
        await self.open()
        async with self._lock:
            result = await asyncio.to_thread(self._sync_chunks_sync, chunks)
            self._last_synced_at = datetime.now(timezone.utc).isoformat()
            return result

    def _sync_chunks_sync(self, chunks: list[RagChunk]) -> tuple[list[RagChunk], int]:
        assert self._conn is not None
        existing = self._existing_hashes_sync()
        incoming_ids = {c.chunk_id for c in chunks}
        stale_ids = [cid for cid in existing if cid not in incoming_ids]
        changed = [c for c in chunks if existing.get(c.chunk_id) != c.content_hash]
        now = datetime.now(timezone.utc).isoformat()
        with self._conn:
            for cid in stale_ids:
                self._delete_chunk_sync(cid)
            for chunk in changed:
                self._upsert_chunk_sync(chunk, now)
        return changed, len(stale_ids)

    def _delete_chunk_sync(self, chunk_id: str) -> None:
        assert self._conn is not None
        self._conn.execute("DELETE FROM rag_chunks WHERE chunk_id = ?", (chunk_id,))
        self._conn.execute("DELETE FROM rag_chunks_fts WHERE chunk_id = ?", (chunk_id,))
        self._conn.execute("DELETE FROM rag_vectors WHERE chunk_id = ?", (chunk_id,))
        if self._vec_loaded:
            self._conn.execute("DELETE FROM rag_vec0 WHERE chunk_id = ?", (chunk_id,))

    def _upsert_chunk_sync(self, chunk: RagChunk, now: str) -> None:
        assert self._conn is not None
        self._conn.execute(
            """INSERT INTO rag_chunks
               (chunk_id, source_kind, source_id, title, symbol, playbook, as_of, content, content_hash, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(chunk_id) DO UPDATE SET
                 source_kind=excluded.source_kind, source_id=excluded.source_id,
                 title=excluded.title, symbol=excluded.symbol, playbook=excluded.playbook,
                 as_of=excluded.as_of, content=excluded.content,
                 content_hash=excluded.content_hash, updated_at=excluded.updated_at""",
            (
                chunk.chunk_id, chunk.source_kind, chunk.source_id, chunk.title,
                chunk.symbol, chunk.playbook, chunk.as_of, chunk.content, chunk.content_hash, now,
            ),
        )
        self._conn.execute("DELETE FROM rag_chunks_fts WHERE chunk_id = ?", (chunk.chunk_id,))
        self._conn.execute(
            "INSERT INTO rag_chunks_fts (chunk_id, title, content, symbol, playbook) VALUES (?, ?, ?, ?, ?)",
            (chunk.chunk_id, chunk.title, chunk.content, chunk.symbol or "", chunk.playbook or ""),
        )

    async def upsert_embeddings(self, items: list[tuple[str, str, list[float]]]) -> None:
        """Persist `(chunk_id, content_hash, vector)` tuples into BLOB and optional `vec0` tables."""
        if not items:
            return
        await self.open()
        async with self._lock:
            await asyncio.to_thread(self._upsert_embeddings_sync, items)

    def _upsert_embeddings_sync(self, items: list[tuple[str, str, list[float]]]) -> None:
        assert self._conn is not None
        with self._conn:
            for chunk_id, chash, vec in items:
                blob = pack_vector_f32(vec)
                self._conn.execute(
                    """INSERT INTO rag_vectors (chunk_id, content_hash, dim, embedding)
                       VALUES (?, ?, ?, ?)
                       ON CONFLICT(chunk_id) DO UPDATE SET
                         content_hash=excluded.content_hash, dim=excluded.dim, embedding=excluded.embedding""",
                    (chunk_id, chash, len(vec), blob),
                )
                if self._vec_loaded and len(vec) == self.dim:
                    self._conn.execute("DELETE FROM rag_vec0 WHERE chunk_id = ?", (chunk_id,))
                    self._conn.execute(
                        "INSERT INTO rag_vec0 (chunk_id, embedding) VALUES (?, ?)",
                        (chunk_id, blob),
                    )

    async def search(
        self,
        *,
        query: str,
        query_vector: list[float] | None = None,
        source_kinds: list[RagSourceKind] | None = None,
        symbol: str | None = None,
        playbook_id: str | None = None,
        limit: int = 8,
    ) -> tuple[list[dict[str, Any]], RagVectorBackend]:
        """Run hybrid FTS5 + vector RRF search with metadata filtering."""
        await self.open()
        async with self._lock:
            return await asyncio.to_thread(
                self._search_sync, query, query_vector, source_kinds, symbol, playbook_id, limit,
            )

    def _search_sync(
        self,
        query: str,
        query_vector: list[float] | None,
        source_kinds: list[RagSourceKind] | None,
        symbol: str | None,
        playbook_id: str | None,
        limit: int,
    ) -> tuple[list[dict[str, Any]], RagVectorBackend]:
        allowed = self._filter_chunk_ids(source_kinds=source_kinds, symbol=symbol, playbook_id=playbook_id)
        if not allowed:
            return [], "fts_only"
        fts_ids = self._fts_search_sync(query, allowed, limit=limit * 2)
        vec_scores, backend = self._vec_search_sync(query_vector, allowed, limit=limit * 2)
        vec_ids = [cid for cid, _ in vec_scores]
        fused = reciprocal_rank_fusion(fts_ids, vec_ids, limit=limit)
        if not fused:
            return [], backend
        rows = self._fetch_chunks_by_ids([cid for cid, _ in fused])
        fts_set = set(fts_ids)
        sim_map = dict(vec_scores)
        results: list[dict[str, Any]] = []
        for cid, rrf_score in fused:
            row = rows.get(cid)
            if row is not None:
                results.append({
                    **row,
                    "rrf_score": rrf_score,
                    "fts_hit": cid in fts_set,
                    "vec_similarity": sim_map.get(cid, 0.0),
                })
        return results, backend

    def _filter_chunk_ids(
        self,
        *,
        source_kinds: list[RagSourceKind] | None,
        symbol: str | None,
        playbook_id: str | None,
    ) -> set[str]:
        assert self._conn is not None
        clauses: list[str] = []
        params: list[Any] = []
        if source_kinds:
            placeholders = ",".join("?" for _ in source_kinds)
            clauses.append(f"source_kind IN ({placeholders})")
            params.extend(source_kinds)
        if symbol:
            clauses.append("symbol = ?")
            params.append(symbol.strip().upper())
        if playbook_id:
            clauses.append("playbook = ?")
            params.append(playbook_id.strip().lower())
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(f"SELECT chunk_id FROM rag_chunks{where}", tuple(params)).fetchall()
        return {str(r["chunk_id"]) for r in rows}

    def _fts_search_sync(self, query: str, allowed: set[str], *, limit: int) -> list[str]:
        assert self._conn is not None
        expr = build_fts_query(query)
        if not expr or not allowed:
            return []
        try:
            rows = self._conn.execute(
                "SELECT chunk_id FROM rag_chunks_fts WHERE rag_chunks_fts MATCH ? ORDER BY bm25(rag_chunks_fts)",
                (expr,),
            ).fetchall()
        except sqlite3.OperationalError:
            return []
        out: list[str] = []
        for r in rows:
            cid = str(r["chunk_id"])
            if cid in allowed:
                out.append(cid)
                if len(out) >= limit:
                    break
        return out

    def _vec_search_sync(
        self,
        query_vector: list[float] | None,
        allowed: set[str],
        *,
        limit: int,
    ) -> tuple[list[tuple[str, float]], RagVectorBackend]:
        assert self._conn is not None
        if not query_vector or len(query_vector) != self.dim or not allowed:
            return [], "fts_only"
        if self._vec_loaded:
            blob = pack_vector_f32(query_vector)
            rows = self._conn.execute(
                "SELECT chunk_id, distance FROM rag_vec0 WHERE embedding MATCH ? AND k = ?",
                (blob, max(limit * 4, 32)),
            ).fetchall()
            ranked = [
                (str(r["chunk_id"]), max(0.0, 1.0 - float(r["distance"])))
                for r in rows
                if str(r["chunk_id"]) in allowed
            ][:limit]
            if len(ranked) >= min(limit, len(allowed)):
                return ranked, "sqlite_vec"
        vec_rows = self._conn.execute(
            "SELECT chunk_id, embedding FROM rag_vectors WHERE dim = ?",
            (self.dim,),
        ).fetchall()
        filtered = [(str(r["chunk_id"]), bytes(r["embedding"])) for r in vec_rows if str(r["chunk_id"]) in allowed]
        backend: RagVectorBackend = "sqlite_vec" if self._vec_loaded else "polars_blob"
        return polars_cosine_top_k(query_vector, filtered, limit=limit), backend

    def _fetch_chunks_by_ids(self, chunk_ids: list[str]) -> dict[str, dict[str, Any]]:
        assert self._conn is not None
        if not chunk_ids:
            return {}
        placeholders = ",".join("?" for _ in chunk_ids)
        rows = self._conn.execute(
            f"""SELECT chunk_id, source_kind, source_id, title, symbol, playbook, as_of, content
                FROM rag_chunks WHERE chunk_id IN ({placeholders})""",
            tuple(chunk_ids),
        ).fetchall()
        return {str(r["chunk_id"]): dict(r) for r in rows}

    async def status(self) -> RagIndexStatus:
        await self.open()
        async with self._lock:
            return await asyncio.to_thread(self._status_sync)

    def _status_sync(self) -> RagIndexStatus:
        assert self._conn is not None
        chunk_count = int(self._conn.execute("SELECT COUNT(*) FROM rag_chunks").fetchone()[0])
        doc_count = int(self._conn.execute("SELECT COUNT(DISTINCT source_kind || ':' || source_id) FROM rag_chunks").fetchone()[0])
        vec_count = int(self._conn.execute("SELECT COUNT(*) FROM rag_vectors WHERE dim = ?", (self.dim,)).fetchone()[0])
        return RagIndexStatus(
            backend=self.vector_backend if vec_count > 0 else "fts_only",
            documents_indexed=doc_count,
            chunks_indexed=chunk_count,
            embeddings_ready=vec_count > 0 and vec_count >= chunk_count,
            last_synced_at=self._last_synced_at,
        )


async def ensure_rag_store(state: Any) -> RagStore:
    """Return the app's open RagStore, lazily creating an in-memory fallback if unset."""
    store = getattr(state, "rag_store", None)
    if store is None:
        store = RagStore(":memory:")
        state.rag_store = store
    await store.open()
    return store
