"""Local SQLite WAL checkpoint store for LangGraph HITL runs (tracing disabled)."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

# Always disable LangSmith / LangChain cloud telemetry before importing LangGraph.
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"

import aiosqlite
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from config import SQLITE_DB_PATH


def default_checkpoint_db_path() -> str:
    """Return a dedicated SQLite checkpoint file sibling to Orbit's main DB."""
    override = os.getenv("AGENT_CHECKPOINT_DB_PATH")
    if override:
        return override
    return str(Path(SQLITE_DB_PATH).with_name("agent_checkpoints.db"))


class AgentCheckpointStore:
    """Owns the aiosqlite WAL connection and AsyncSqliteSaver lifecycle."""

    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or default_checkpoint_db_path()
        self._conn: aiosqlite.Connection | None = None
        self._saver: AsyncSqliteSaver | None = None

    @property
    def saver(self) -> AsyncSqliteSaver | None:
        return self._saver

    async def open(self) -> AsyncSqliteSaver:
        if self._saver is not None:
            return self._saver
        conn = await aiosqlite.connect(self.db_path)
        if self.db_path != ":memory:":
            await conn.execute("PRAGMA journal_mode=WAL")
            await conn.execute("PRAGMA synchronous=NORMAL")
        await conn.execute("PRAGMA busy_timeout=5000")
        saver = AsyncSqliteSaver(conn)
        await saver.setup()
        self._conn = conn
        self._saver = saver
        return saver

    async def close(self) -> None:
        conn = self._conn
        self._conn = None
        self._saver = None
        if conn is not None:
            await conn.close()


async def ensure_checkpoint_saver(state: Any) -> AsyncSqliteSaver:
    """Return the app's open AsyncSqliteSaver, lazily opening an in-memory store if unset."""
    store = getattr(state, "agent_checkpoints", None)
    if store is None:
        store = AgentCheckpointStore(":memory:")
        state.agent_checkpoints = store
    return await store.open()
