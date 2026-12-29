"""Layers 2-4 read-only SQLite execution: mode=ro URI, set_authorizer, timeout, and row cap."""
from __future__ import annotations

import asyncio
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from domain.sql_guard import ALLOWED_TABLES, MAX_SQL_ROWS, SqlGuardError, validate_readonly_sql
from models.agent_analytics import AnalyticsCellValue

_DENIED_FUNCTIONS = frozenset({
    "load_extension",
    "sqlite_version",
    "sqlite_source_id",
    "sqlite_compileoption_used",
    "sqlite_compileoption_get",
    "randomblob",
    "zeroblob",
    "printf",
    "format",
})
_MAX_CELL_CHARS = 256


@dataclass(frozen=True)
class SqlExecutionResult:
    sql: str
    columns: list[str]
    rows: list[dict[str, AnalyticsCellValue]]
    row_count: int
    truncated: bool


class SqlExecutionError(RuntimeError):
    """Raised when a validated SQL query times out or fails at SQLite runtime."""


def _readonly_authorizer(
    action: int,
    arg1: str | None,
    arg2: str | None,
    _dbname: str | None,
    _source: str | None,
) -> int:
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ:
        table = (arg1 or "").lower()
        return sqlite3.SQLITE_OK if table in ALLOWED_TABLES else sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_FUNCTION:
        fn = (arg2 or "").lower()
        return sqlite3.SQLITE_DENY if fn in _DENIED_FUNCTIONS else sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _clean_cell(val: Any) -> AnalyticsCellValue:
    if val is None or isinstance(val, (bool, int)):
        return val
    if isinstance(val, str):
        return val[:_MAX_CELL_CHARS]
    if isinstance(val, float):
        return round(val, 4)
    return str(val)[:_MAX_CELL_CHARS]


def _execute_sync(
    db_path: str,
    validated_sql: str,
    *,
    timeout_seconds: float,
    max_rows: int,
    max_steps: int = 500,
) -> SqlExecutionResult:
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
    try:
        conn.execute("PRAGMA query_only = ON")
        conn.set_authorizer(_readonly_authorizer)
        deadline = time.monotonic() + timeout_seconds
        steps = 0

        def _progress() -> int:
            nonlocal steps
            steps += 1
            if steps > max_steps or time.monotonic() > deadline:
                return 1
            return 0

        conn.set_progress_handler(_progress, 10 if max_steps <= 10 else 1000)
        cursor = conn.execute(validated_sql)
        columns = [d[0] for d in (cursor.description or [])]
        fetched = cursor.fetchmany(max_rows + 1)
        truncated = len(fetched) > max_rows
        limited = fetched[:max_rows]
        rows = [
            {col: _clean_cell(val) for col, val in zip(columns, raw_row)}
            for raw_row in limited
        ]
        return SqlExecutionResult(
            sql=validated_sql,
            columns=columns,
            rows=rows,
            row_count=len(rows),
            truncated=truncated,
        )
    except sqlite3.OperationalError as exc:
        msg = str(exc)
        if "interrupted" in msg.lower():
            raise SqlExecutionError("Query timed out before completing.") from None
        raise SqlExecutionError(f"Read-only SQL execution failed: {msg}") from None
    except sqlite3.DatabaseError as exc:
        raise SqlExecutionError(f"Read-only SQL execution blocked: {exc}") from None
    finally:
        conn.close()


async def run_readonly_analytics_sql(
    db_path: str,
    raw_sql: str,
    *,
    timeout_seconds: float = 1.5,
    max_rows: int = MAX_SQL_ROWS,
    max_steps: int = 500,
) -> SqlExecutionResult:
    """Validate via Layer 1 (`sqlglot`) and execute via Layers 2-4 in a worker thread."""
    validated_sql = validate_readonly_sql(raw_sql, max_rows=max_rows)
    return await asyncio.to_thread(
        _execute_sync,
        db_path,
        validated_sql,
        timeout_seconds=timeout_seconds,
        max_rows=max_rows,
        max_steps=max_steps,
    )
