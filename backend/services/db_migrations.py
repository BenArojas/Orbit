"""Forward-only SQLite migrations, rehearsed on a copy before touching data."""

from __future__ import annotations

import os
import sqlite3
import tempfile
from collections.abc import Callable
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

Migration = Callable[[sqlite3.Connection], None]

def local_watchlists(conn: sqlite3.Connection) -> None:
    execute_schema(conn, """
        CREATE TABLE orbit_watchlists (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            position INTEGER NOT NULL
        );
        CREATE TABLE orbit_watchlist_rows (
            watchlist_id TEXT NOT NULL REFERENCES orbit_watchlists(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            data_json TEXT NOT NULL,
            PRIMARY KEY (watchlist_id, position)
        );
    """)


def broker_records(conn: sqlite3.Connection) -> None:
    execute_schema(conn, """
        CREATE TABLE broker_executions (
            execution_id TEXT PRIMARY KEY,
            payload_json TEXT NOT NULL
        );
        CREATE TABLE broker_commissions (
            execution_id TEXT PRIMARY KEY,
            payload_json TEXT NOT NULL
        );
    """)


def plan_engine(conn: sqlite3.Connection) -> None:
    execute_schema(conn, """
        CREATE TABLE engine_plans (id TEXT PRIMARY KEY, revision INTEGER NOT NULL, payload TEXT NOT NULL);
        CREATE TABLE engine_revisions (plan_id TEXT NOT NULL, revision INTEGER NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(plan_id, revision));
        CREATE TABLE engine_bindings (plan_id TEXT PRIMARY KEY REFERENCES engine_plans(id), account_hash TEXT NOT NULL);
        CREATE TABLE engine_orders (order_ref TEXT PRIMARY KEY, plan_id TEXT NOT NULL REFERENCES engine_plans(id), revision INTEGER NOT NULL, payload TEXT NOT NULL, submitted INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE engine_trades (plan_id TEXT PRIMARY KEY REFERENCES engine_plans(id), payload TEXT NOT NULL);
        CREATE TABLE engine_events (event_id TEXT PRIMARY KEY, plan_id TEXT NOT NULL REFERENCES engine_plans(id), kind TEXT NOT NULL, payload TEXT NOT NULL);
        CREATE TABLE engine_guard_state (id INTEGER PRIMARY KEY CHECK(id=1), cooldown_until TEXT);
        INSERT INTO engine_guard_state VALUES (1, NULL);
    """)


def execute_schema(conn: sqlite3.Connection, script: str) -> None:
    """Unlike executescript(), preserve the caller's transaction."""
    statement = ""
    for line in script.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            conn.execute(statement)
            statement = ""
    if statement.strip():
        raise ValueError("Incomplete migration SQL")


def broker_positions(conn: sqlite3.Connection) -> None:
    execute_schema(conn, """
        CREATE TABLE broker_position_baselines (
            account_hash TEXT PRIMARY KEY, observed_at TEXT NOT NULL,
            payload TEXT NOT NULL, executions TEXT NOT NULL
        );
        CREATE TABLE broker_position_changes (
            id INTEGER PRIMARY KEY, payload TEXT NOT NULL
        );
    """)


def chart_plan_drafts(conn: sqlite3.Connection) -> None:
    execute_schema(conn, """
        CREATE TABLE chart_plan_drafts (
            id TEXT PRIMARY KEY,
            revision INTEGER NOT NULL,
            payload TEXT NOT NULL,
            finalized INTEGER NOT NULL CHECK (finalized IN (0, 1))
        );
    """)


def history_and_contract_cache(conn: sqlite3.Connection) -> None:
    execute_schema(conn, """
        CREATE TABLE market_bars_daily (
            conid INTEGER NOT NULL,
            bar_date TEXT NOT NULL,
            ts_ms INTEGER NOT NULL,
            open REAL NOT NULL,
            high REAL NOT NULL,
            low REAL NOT NULL,
            close REAL NOT NULL,
            volume REAL NOT NULL,
            PRIMARY KEY (conid, bar_date)
        );
        CREATE TABLE contract_metadata_cache (
            conid INTEGER PRIMARY KEY,
            symbol TEXT NOT NULL,
            sec_type TEXT NOT NULL,
            currency TEXT NOT NULL,
            primary_exchange TEXT NOT NULL,
            earliest_at INTEGER,
            metadata_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX idx_contract_cache_symbol ON contract_metadata_cache (symbol, sec_type, currency);
    """)


def scenario_trees(conn: sqlite3.Connection) -> None:
    execute_schema(conn, """
        CREATE TABLE scenario_trees (
            id TEXT PRIMARY KEY,
            root_plan_id TEXT NOT NULL REFERENCES engine_plans(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            underlying_conid INTEGER NOT NULL,
            underlying_symbol TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE scenario_nodes (
            id TEXT PRIMARY KEY,
            tree_id TEXT NOT NULL REFERENCES scenario_trees(id) ON DELETE CASCADE,
            parent_node_id TEXT REFERENCES scenario_nodes(id) ON DELETE CASCADE,
            plan_id TEXT NOT NULL REFERENCES engine_plans(id) ON DELETE CASCADE,
            label TEXT NOT NULL,
            branch_kind TEXT NOT NULL CHECK(branch_kind IN ('primary', 'on_target', 'on_invalidation', 'on_reclaim', 'conditional')),
            trigger_price TEXT,
            trigger_condition TEXT CHECK(trigger_condition IN ('above', 'below', 'at_level') OR trigger_condition IS NULL),
            status TEXT NOT NULL DEFAULT 'ready',
            created_at TEXT NOT NULL
        );
        CREATE INDEX idx_scenario_nodes_tree ON scenario_nodes (tree_id);
        CREATE INDEX idx_scenario_nodes_plan ON scenario_nodes (plan_id);
    """)


def track4_discovery_and_catalysts(conn: sqlite3.Connection) -> None:
    execute_schema(conn, """
        CREATE TABLE catalyst_calendar_cache (
            conid INTEGER PRIMARY KEY,
            symbol TEXT NOT NULL,
            earnings_date TEXT,
            ex_dividend_date TEXT,
            earnings_status TEXT NOT NULL,
            dividend_status TEXT NOT NULL,
            source TEXT NOT NULL,
            fetched_date TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );
        CREATE INDEX idx_catalyst_cache_symbol ON catalyst_calendar_cache (symbol);
        CREATE TABLE playbook_presets (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            description TEXT NOT NULL DEFAULT '',
            settings_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
    """)


def track5_review_journal(conn: sqlite3.Connection) -> None:
    execute_schema(conn, """
        CREATE TABLE trade_journal_entries (
            plan_id TEXT PRIMARY KEY REFERENCES engine_plans(id) ON DELETE CASCADE,
            tags_json TEXT NOT NULL DEFAULT '[]',
            notes TEXT NOT NULL DEFAULT '',
            market_posture TEXT CHECK(market_posture IN ('healthy', 'selective', 'defensive') OR market_posture IS NULL),
            updated_at TEXT NOT NULL
        );
    """)


def plan_engine_indexes(conn: sqlite3.Connection) -> None:
    execute_schema(conn, """
        CREATE INDEX IF NOT EXISTS idx_engine_orders_plan ON engine_orders (plan_id, submitted);
        CREATE INDEX IF NOT EXISTS idx_engine_events_plan_kind ON engine_events (plan_id, kind);
        CREATE INDEX IF NOT EXISTS idx_engine_bindings_account ON engine_bindings (account_hash);
        CREATE INDEX IF NOT EXISTS idx_chart_plan_drafts_open ON chart_plan_drafts (finalized);
    """)


def agent_debriefs(conn: sqlite3.Connection) -> None:
    execute_schema(conn, """
        CREATE TABLE agent_debriefs (
            id TEXT PRIMARY KEY,
            account_hash TEXT NOT NULL,
            session_date TEXT NOT NULL,
            status TEXT NOT NULL,
            content TEXT NOT NULL,
            metrics_json TEXT NOT NULL,
            checks_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (account_hash, session_date)
        );
        CREATE INDEX IF NOT EXISTS idx_agent_debriefs_date
            ON agent_debriefs (session_date DESC);
    """)


def themes_workspace(conn: sqlite3.Connection) -> None:
    execute_schema(conn, """
        CREATE TABLE custom_themes (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            benchmark_symbol TEXT,
            symbols_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE theme_thresholds (
            id INTEGER PRIMARY KEY CHECK(id = 1),
            entry_max_atr REAL NOT NULL,
            trim_min_atr REAL NOT NULL,
            breadth_floor_pct REAL NOT NULL,
            min_price_usd REAL NOT NULL,
            min_avg_dollar_vol REAL NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE theme_trim_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            theme_id TEXT,
            trimmed_pct REAL NOT NULL,
            price REAL NOT NULL,
            atr_from_sma50 REAL,
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE INDEX idx_theme_trims_symbol ON theme_trim_events (symbol, created_at DESC);
        CREATE TABLE theme_weekly_snapshots (
            iso_week TEXT NOT NULL,
            theme_id TEXT NOT NULL,
            rank INTEGER NOT NULL,
            rs_score INTEGER NOT NULL,
            above_sma50 INTEGER NOT NULL CHECK(above_sma50 IN (0, 1)),
            recorded_at TEXT NOT NULL,
            PRIMARY KEY (iso_week, theme_id)
        );
    """)


def _check(conn: sqlite3.Connection) -> None:
    if [row[0] for row in conn.execute("PRAGMA integrity_check")] != ["ok"]:
        raise sqlite3.DatabaseError("Migration integrity check failed")
    if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise sqlite3.IntegrityError("Migration foreign-key check failed")


def _apply(conn: sqlite3.Connection, migrations: tuple[Migration, ...]) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations "
        "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    for number, migrate in enumerate(migrations, start=1):
        if number <= version:
            continue
        migrate(conn)
        if not conn.in_transaction:
            raise sqlite3.DatabaseError("Migration unexpectedly committed its transaction")
        conn.execute(
            "INSERT INTO schema_migrations VALUES (?, ?)",
            (number, datetime.now(timezone.utc).isoformat()),
        )
        conn.execute(f"PRAGMA user_version = {number}")
    _check(conn)


def migrate_database(
    conn: sqlite3.Connection, db_path: str, migrations: tuple[Migration, ...]
) -> Path | None:
    """Keep a private SQLite backup, rehearse, then migrate atomically.

    A write reservation prevents another process changing the source between
    the backup and application. SQLite backup includes committed WAL contents.
    Failures roll back the source; the backup remains available for recovery.
    """
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > len(migrations):
        raise sqlite3.DatabaseError("Database was created by a newer Orbit version")
    if version == len(migrations):
        return None

    backup_path: Path | None = None
    with tempfile.TemporaryDirectory(prefix="orbit-migration-") as temporary:
        copy_path = Path(temporary) / "validation.db"
        if db_path == ":memory:":
            with closing(sqlite3.connect(copy_path)) as copy:
                conn.backup(copy)
        conn.execute("BEGIN IMMEDIATE")
        try:
            # Another startup may have finished migrating while we waited.
            locked_version = conn.execute("PRAGMA user_version").fetchone()[0]
            if locked_version > len(migrations):
                raise sqlite3.DatabaseError("Database was created by a newer Orbit version")
            if locked_version == len(migrations):
                conn.rollback()
                return None
            if db_path != ":memory:":
                source = Path(db_path).resolve()
                directory = source.parent / f"{source.name}.backups"
                directory.mkdir(mode=0o700, exist_ok=True)
                stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
                backup_path = directory / f"v{locked_version}-{stamp}-{uuid4().hex}.db"
                fd = os.open(backup_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                os.close(fd)
                with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as reader:
                    with closing(sqlite3.connect(backup_path)) as backup:
                        reader.backup(backup)
                        _check(backup)
                        with closing(sqlite3.connect(copy_path)) as copy:
                            backup.backup(copy)
            with closing(sqlite3.connect(copy_path)) as copy:
                copy.row_factory = sqlite3.Row
                copy.execute("PRAGMA foreign_keys=ON")
                copy.execute("BEGIN IMMEDIATE")
                _apply(copy, migrations)
                copy.commit()
                _check(copy)
            _apply(conn, migrations)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    return backup_path
