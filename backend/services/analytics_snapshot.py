"""Lazy-automatic flat read-only SQLite snapshot for safe Review NL-to-SQL analytics."""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import SQLITE_DB_PATH
from domain.trade_results import project_trades

ANALYTICS_SCHEMA_DOC = """Tables available (SQLite, read-only):
1. review_trades(plan_id TEXT, symbol TEXT, instrument TEXT, direction TEXT, playbook TEXT, status TEXT,
   opened_date TEXT, closed_date TEXT, time_of_day TEXT, market_posture TEXT, discipline TEXT,
   realized_r REAL, net_realized_usd REAL, planned_risk_usd REAL, slippage_cents REAL, slippage_r REAL,
   mae_r REAL, mfe_r REAL, tags TEXT)
2. review_debriefs(session_date TEXT, closed_trades INTEGER, open_trades INTEGER,
   followed_plan_count INTEGER, deviated_count INTEGER, unmatched_count INTEGER,
   average_r REAL, avg_slippage_cents REAL, net_realized_usd REAL)
3. review_playbooks(playbook_id TEXT, name TEXT, source_type TEXT)"""


def default_analytics_db_path() -> str:
    override = os.getenv("AGENT_ANALYTICS_DB_PATH")
    if override:
        return override
    return str(Path(SQLITE_DB_PATH).with_name("agent_analytics.db"))


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _to_int(val: Any) -> int:
    try:
        return int(val or 0)
    except (TypeError, ValueError):
        return 0


def _trade_row(trade: dict[str, Any], *, include_usd: bool) -> tuple[Any, ...]:
    eq = trade.get("execution_quality") or {}
    exc = trade.get("excursion") or {}
    journal = trade.get("journal") or {}
    tags = ",".join(str(t) for t in (journal.get("tags") or []) if t)
    return (
        str(trade.get("plan_id") or ""),
        str(trade.get("symbol") or "").upper() or None,
        str(trade.get("instrument") or "stock"),
        str(trade.get("direction") or "long"),
        str(trade.get("playbook") or "unclassified"),
        str(trade.get("status") or "unknown"),
        str(trade.get("opened_at") or "")[:10] or None,
        str(trade.get("closed_at") or "")[:10] or None,
        str(trade.get("time_of_day") or "unknown"),
        journal.get("market_posture") or "unrecorded",
        str(trade.get("discipline") or "unknown"),
        _to_float(trade.get("realized_r")),
        _to_float(trade.get("net_realized_usd")) if include_usd else None,
        _to_float(trade.get("planned_risk_usd")) if include_usd else None,
        _to_float(eq.get("slippage_cents")),
        _to_float(eq.get("slippage_r")),
        _to_float(exc.get("mae_r")),
        _to_float(exc.get("mfe_r")),
        tags,
    )


def _debrief_row(row: dict[str, Any], *, include_usd: bool) -> tuple[Any, ...]:
    m = row.get("metrics") or {}
    return (
        str(row.get("session_date") or ""),
        _to_int(m.get("closed_trades")),
        _to_int(m.get("open_trades")),
        _to_int(m.get("followed_plan_count")),
        _to_int(m.get("deviated_count")),
        _to_int(m.get("unmatched_count")),
        _to_float(m.get("average_r")),
        _to_float(m.get("avg_slippage_cents")),
        _to_float(m.get("net_realized_usd")) if include_usd else None,
    )


def _playbook_rows(active_json: str | None, presets: list[dict[str, Any]]) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    if active_json:
        try:
            parsed = json.loads(active_json)
        except (TypeError, ValueError):
            parsed = None
        if isinstance(parsed, dict):
            for key in sorted(parsed):
                rows.append((str(key), str(key).upper(), "active"))
    for preset in presets:
        pid = str(preset.get("id") or "").strip()
        name = str(preset.get("name") or "").strip()
        if pid and name:
            rows.append((pid, name, "preset"))
    return rows


def _rebuild_snapshot_sync(
    db_path: str,
    trade_rows: list[tuple[Any, ...]],
    debrief_rows: list[tuple[Any, ...]],
    playbook_rows: list[tuple[str, str, str]],
) -> None:
    target = Path(db_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_suffix(".db.tmp")
    if tmp_path.exists():
        tmp_path.unlink()
    conn = sqlite3.connect(str(tmp_path))
    try:
        with conn:
            conn.execute("""
                CREATE TABLE review_trades (
                    plan_id TEXT PRIMARY KEY,
                    symbol TEXT,
                    instrument TEXT,
                    direction TEXT,
                    playbook TEXT,
                    status TEXT,
                    opened_date TEXT,
                    closed_date TEXT,
                    time_of_day TEXT,
                    market_posture TEXT,
                    discipline TEXT,
                    realized_r REAL,
                    net_realized_usd REAL,
                    planned_risk_usd REAL,
                    slippage_cents REAL,
                    slippage_r REAL,
                    mae_r REAL,
                    mfe_r REAL,
                    tags TEXT
                )
            """)
            conn.execute("""
                CREATE TABLE review_debriefs (
                    session_date TEXT PRIMARY KEY,
                    closed_trades INTEGER,
                    open_trades INTEGER,
                    followed_plan_count INTEGER,
                    deviated_count INTEGER,
                    unmatched_count INTEGER,
                    average_r REAL,
                    avg_slippage_cents REAL,
                    net_realized_usd REAL
                )
            """)
            conn.execute("""
                CREATE TABLE review_playbooks (
                    playbook_id TEXT PRIMARY KEY,
                    name TEXT,
                    source_type TEXT
                )
            """)
            conn.executemany(
                "INSERT OR REPLACE INTO review_trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                trade_rows,
            )
            conn.executemany(
                "INSERT OR REPLACE INTO review_debriefs VALUES (?,?,?,?,?,?,?,?,?)",
                debrief_rows,
            )
            conn.executemany(
                "INSERT OR REPLACE INTO review_playbooks VALUES (?,?,?)",
                playbook_rows,
            )
    finally:
        conn.close()
    os.replace(tmp_path, target)


class AnalyticsSnapshotStore:
    """Maintains an atomically-swapped read-only analytics snapshot refreshed lazily."""

    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or default_analytics_db_path()
        self._lock = asyncio.Lock()
        self._last_sig: tuple[int, bool] | None = None

    async def refresh_if_needed(self, db: Any, *, include_usd: bool = False) -> str:
        """Refresh the snapshot file if the primary DB write sequence changed."""
        async with self._lock:
            write_seq = int(getattr(db, "_write_seq", -1))
            sig = (write_seq, include_usd)
            if write_seq >= 0 and self._last_sig == sig and Path(self.db_path).exists():
                return self.db_path
            trades: list[dict[str, Any]] = []
            if hasattr(db, "review_records"):
                records = await db.review_records()
                trades, _ = project_trades(records, datetime.now(timezone.utc))
            debriefs = await db.list_agent_debriefs() if hasattr(db, "list_agent_debriefs") else []
            active_pb = await db.get_setting("orbit.engine.playbooks") if hasattr(db, "get_setting") else None
            presets = await db.list_playbook_presets() if hasattr(db, "list_playbook_presets") else []
            trade_rows = [_trade_row(t, include_usd=include_usd) for t in trades if t.get("plan_id")]
            debrief_rows = [_debrief_row(d, include_usd=include_usd) for d in debriefs if d.get("session_date")]
            pb_rows = _playbook_rows(active_pb, presets)
            await asyncio.to_thread(_rebuild_snapshot_sync, self.db_path, trade_rows, debrief_rows, pb_rows)
            self._last_sig = sig
            return self.db_path
