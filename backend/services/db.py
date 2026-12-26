"""
SQLite database service for Orbit.

This is the app's local "memory" — it stores data that IBKR doesn't
store for us and that needs to survive app restarts:

  - Trigger rules (e.g., "alert me when AAPL RSI < 30")
  - Trigger hits (log of when a trigger rule actually fired)
  - Settings (scan interval, default timeframe, etc.)

  - Local watchlists after one read-only Client Portal import
  - Executions and commissions, deduplicated by IBKR execution ID

── Orbit integration ──────────────────────────────────────────────
The `instruments` table is the one piece of the current Parallax-owned
schema that other Orbit modules will read from:

  MoonMarket  → reads instruments to display symbol/name in portfolio

Both modules use conid as their primary key. Instruments gets populated
lazily here in Parallax whenever we resolve a conid for the first time
(via IBKR search). Other modules are read-only consumers — they never
write to this table.

All database access goes through this module. No other file should
write raw SQL — they call these functions instead.

The database is a single file (currently parallax.db) that lives next to the app.
It's never deleted unless you manually remove it. Closing the app,
restarting your computer — the data stays.
"""

import asyncio
import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import Any

# Eastern Time — where US equity market sessions are anchored.
# Dedup keys use ET dates so a rule that fires at 23:59 ET and again at
# 00:01 ET rolls over correctly relative to market days, not UTC.
_ET = ZoneInfo("America/New_York")

from config import SQLITE_DB_PATH
from services.db_migrations import broker_positions, broker_records, chart_plan_drafts, history_and_contract_cache, local_watchlists, migrate_database, plan_engine, plan_engine_indexes, scenario_trees, track4_discovery_and_catalysts, track5_review_journal
from services.db_catalysts import DbCatalysts
from services.plan_store import PlanStore
from services.scenario_store import ScenarioStore
from services.broker_position_store import BrokerPositionStore
from services.review_store import ReviewStore
from services.db_baseline import DbBaseline
from services.db_trigger_rules import DbTriggerRules
from services.db_setup_plans import DbSetupPlans
from services.db_trigger_hits import DbTriggerHits
from services.db_preferences import DbPreferences, DEFAULT_PULSE_ITEMS
from services.db_watchlists import DbWatchlists
from services.db_broker_records import DbBrokerRecords
from services.db_instruments import DbInstruments
from services.db_chart_records import DbChartRecords
from services.db_history_store import DbHistoryStore
from services.setup_evidence import US_EXTENDED, US_RTH, evidence_is_current, setup_timestamps

log = logging.getLogger("parallax.db")


# ── Market Pulse defaults ──────────────────────────────────────
#
# Default tickers shown in the dashboard's Market Pulse bar.
# Order matches the approved Layout A v2 mockup (SPX-first).
# Kept alongside the other DB defaults so `seed_defaults()` and the
# POST /pulse-config/reset endpoint share one source of truth.
#
# Tuple shape: (label, resolve, sec_type). `sec_type` is an optional
# hint routed through to IBKR's /iserver/secdef/search — the empty
# string means "no hint, default to STK with the fallback chain".
# Non-STK entries must spell it out explicitly:
#   - XAUUSD / XAGUSD are CMDTY metal-spot contracts (OTC).
#   - USD.ILS is a currency pair — IBKR resolves it under STK in the
#     search endpoint despite being a cash product, so no hint needed.
#
# DXY intentionally omitted: IBKR Client Portal Web API does NOT expose
# the ICE Dollar Index (returns {"error": "No symbol found"}). Users
# who want a dollar proxy can add UUP manually.
class DatabaseService(
    PlanStore, ScenarioStore, BrokerPositionStore, ReviewStore, DbBaseline,
    DbTriggerRules,
    DbSetupPlans,
    DbTriggerHits,
    DbPreferences,
    DbWatchlists,
    DbBrokerRecords,
    DbInstruments,
    DbChartRecords,
    DbHistoryStore,
    DbCatalysts,
):
    """
    Async-friendly SQLite service.

    SQLite itself is synchronous (it blocks while reading/writing), so we
    run all queries in a thread pool using asyncio.to_thread(). This way
    the rest of the app doesn't freeze while waiting for the database.

    Created once during FastAPI startup, shared across the whole app.
    """

    def __init__(self, db_path: str = SQLITE_DB_PATH) -> None:
        self.db_path = db_path
        self._conn: sqlite3.Connection | None = None
        # Phase 8 hotfix: the service shares one sqlite3.Connection across
        # asyncio.to_thread worker threads (check_same_thread=False). The
        # Python sqlite3 module's connection object is NOT safe for
        # concurrent use — two workers calling .execute() / .commit() on
        # the same connection simultaneously can raise
        # `sqlite3.ProgrammingError: bad parameter or other API misuse`
        # (SQLITE_MISUSE, error code 21). This bit us during sectors
        # cold-start where 11 parallel get_conid() calls fan out to 11
        # parallel upsert_cached_conid() writes. Serialize all writes
        # behind this asyncio.Lock so only one thread touches the shared
        # connection at a time. Reads bypass the lock — SQLite's WAL mode
        # serialises read-vs-write at the file level, and the existing
        # _fetchone / _fetchall paths are short-lived reads.
        self._write_lock = asyncio.Lock()
        self._write_seq = 0
        self.migration_backup_path: str | None = None

    # ── Lifecycle ────────────────────────────────────────────

    async def initialize(self) -> None:
        """
        Open the database connection and create tables if they don't exist.
        Called once during app startup (in main.py lifespan).
        """
        self._conn = await asyncio.to_thread(self._initialize)
        log.info("SQLite database initialized at %s", self.db_path)

    def _initialize(self) -> sqlite3.Connection:
        conn = self._connect()
        try:
            backup = migrate_database(
                conn, self.db_path, (self._baseline_schema, local_watchlists, broker_records, plan_engine, broker_positions, chart_plan_drafts, history_and_contract_cache, scenario_trees, track4_discovery_and_catalysts, track5_review_journal, plan_engine_indexes)
            )
            self.migration_backup_path = str(backup) if backup else None
            conn.execute("PRAGMA journal_mode=WAL")
            return conn
        except BaseException:
            conn.close()
            raise

    @staticmethod
    def _baseline_schema(conn: sqlite3.Connection) -> None:
        # Reuse the legacy schema without publishing a rehearsal connection
        # on the live service. Later changes get a new numbered migration.
        schema = DatabaseService.__new__(DatabaseService)
        schema._conn = conn
        schema._create_tables()
        schema._migrate()

    async def connect(self) -> None:
        """Alias for :meth:`initialize` used by tests and newer call sites."""
        await self.initialize()

    async def fetch_all(self, query: str, params: tuple = ()) -> list[dict]:
        """Run a SELECT and return a list of dict rows."""
        def _do() -> list[dict]:
            assert self._conn is not None
            cur = self._conn.execute(query, params)
            cols = [d[0] for d in cur.description] if cur.description else []
            return [dict(zip(cols, row)) for row in cur.fetchall()]
        return await self._run_read(_do)

    async def execute(self, query: str, params: tuple = ()) -> None:
        """Run a one-off write."""
        def _do() -> None:
            assert self._conn is not None
            with self._conn:
                self._conn.execute(query, params)
        await self._run_write(_do)
        lowered = query.lower()
        if "trigger_match_state" in lowered or "trigger_rules" in lowered:
            self._invalidate_trigger_match_cache()

    async def close(self) -> None:
        """Close the database connection. Called during app shutdown."""
        if self._conn:
            await asyncio.to_thread(self._conn.close)
            self._conn = None
            self._invalidate_trigger_match_cache()
            log.info("SQLite connection closed.")

    def _connect(self) -> sqlite3.Connection:
        """
        Create a new SQLite connection with useful settings.

        - WAL mode: Allows reading and writing at the same time (faster).
        - Row factory: Lets us access columns by name instead of index.
        - Foreign keys: Enforces relationships between tables.
        """
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row  # Access columns by name: row["symbol"]
        conn.execute("PRAGMA foreign_keys=ON")  # Enforce table relationships
        return conn

    # ── Internal helpers ─────────────────────────────────────

    def _execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        """Run a single SQL statement. Used internally."""
        assert self._conn is not None
        return self._conn.execute(sql, params)

    def _fetchone(self, sql: str, params: tuple = ()) -> dict | None:
        """Run a query and return one row as a dictionary, or None."""
        cursor = self._execute(sql, params)
        row = cursor.fetchone()
        return dict(row) if row else None

    def _fetchall(self, sql: str, params: tuple = ()) -> list[dict]:
        """Run a query and return all rows as a list of dictionaries."""
        cursor = self._execute(sql, params)
        return [dict(row) for row in cursor.fetchall()]

    async def _run_write(self, fn):
        """Serialise a synchronous SQLite write through the global write
        lock and dispatch it to the asyncio thread pool.

        Phase 8 hotfix: Python's `sqlite3.Connection` is not safe for
        concurrent use from multiple threads, even with
        `check_same_thread=False`. Two `asyncio.to_thread` workers
        hitting the same connection's cursor simultaneously can raise
        SQLITE_MISUSE ('bad parameter or other API misuse') or
        'cannot start a transaction within a transaction'. All write
        helpers in this class now go through this helper so the
        connection is touched by at most one worker at a time.

        Reads also go through this same lock — earlier we let them
        bypass for "read concurrency" but in practice the dashboard
        cold-start fires ~14 parallel `get_cached_conid` calls which
        was the source of intermittent SQLITE_MISUSE errors (observed
        for the /market/conid/USO route). SQLite reads on the shared
        connection are microsecond-fast, so the lost concurrency is
        negligible.
        """
        async with self._write_lock:
            result = await asyncio.to_thread(fn)
            self._write_seq += 1
            return result

    async def _run_read(self, fn):
        """Serialise a synchronous SQLite read through the same lock as
        writes. See _run_write for the rationale — concurrent reads on
        the same Connection object corrupt cursor state."""
        async with self._write_lock:
            return await asyncio.to_thread(fn)
