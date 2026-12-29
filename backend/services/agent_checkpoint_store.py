"""Local SQLite WAL checkpoint store for LangGraph HITL runs (tracing disabled, strict msgpack)."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

# Disable LangSmith cloud telemetry and enforce strict msgpack deserialization before importing LangGraph.
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"
os.environ["LANGGRAPH_STRICT_MSGPACK"] = "true"

import aiosqlite
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from config import SQLITE_DB_PATH

_MAX_THREAD_LOCKS = 256


def default_checkpoint_db_path() -> str:
    """Return a dedicated SQLite checkpoint file sibling to Orbit's main DB."""
    override = os.getenv("AGENT_CHECKPOINT_DB_PATH")
    if override:
        return override
    return str(Path(SQLITE_DB_PATH).with_name("agent_checkpoints.db"))


class AgentCheckpointStore:
    """Owns the aiosqlite WAL connection, strict AsyncSqliteSaver, and per-thread resume locks."""

    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or default_checkpoint_db_path()
        self._conn: aiosqlite.Connection | None = None
        self._saver: AsyncSqliteSaver | None = None
        self._open_lock = asyncio.Lock()
        self._thread_locks: dict[str, asyncio.Lock] = {}

    @property
    def saver(self) -> AsyncSqliteSaver | None:
        return self._saver

    def thread_lock(self, thread_id: str) -> asyncio.Lock:
        """Return a per-thread asyncio.Lock to prevent concurrent resume TOCTOU races."""
        lock = self._thread_locks.get(thread_id)
        if lock is None:
            if len(self._thread_locks) >= _MAX_THREAD_LOCKS:
                idle = [tid for tid, lk in self._thread_locks.items() if not lk.locked()]
                for tid in idle[: _MAX_THREAD_LOCKS // 2]:
                    self._thread_locks.pop(tid, None)
            lock = asyncio.Lock()
            self._thread_locks[thread_id] = lock
        return lock

    async def open(self) -> AsyncSqliteSaver:
        if self._saver is not None:
            return self._saver
        async with self._open_lock:
            if self._saver is not None:
                return self._saver
            conn = await aiosqlite.connect(self.db_path)
            try:
                if self.db_path != ":memory:":
                    await conn.execute("PRAGMA journal_mode=WAL")
                    await conn.execute("PRAGMA synchronous=NORMAL")
                await conn.execute("PRAGMA busy_timeout=5000")
                saver = AsyncSqliteSaver(conn, serde=JsonPlusSerializer(allowed_msgpack_modules=None))
                await saver.setup()
            except BaseException:
                await conn.close()
                raise
            self._conn = conn
            self._saver = saver
            return saver

    async def close(self) -> None:
        conn = self._conn
        self._conn = None
        self._saver = None
        self._thread_locks.clear()
        if conn is not None:
            await conn.close()


def _get_or_create_store(state: Any) -> AgentCheckpointStore:
    store = getattr(state, "agent_checkpoints", None)
    if store is None:
        store = AgentCheckpointStore(":memory:")
        state.agent_checkpoints = store
    return store


async def ensure_checkpoint_saver(state: Any) -> AsyncSqliteSaver:
    """Return the app's open AsyncSqliteSaver, lazily opening an in-memory store if unset."""
    return await _get_or_create_store(state).open()


def checkpoint_thread_lock(state: Any, thread_id: str) -> asyncio.Lock:
    """Return the per-thread lock serializing resume operations on a checkpoint thread."""
    return _get_or_create_store(state).thread_lock(thread_id)
