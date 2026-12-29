from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from services.db import DatabaseService
from services.db_migrations import broker_positions, broker_records, local_watchlists, migrate_database, plan_engine


def test_migrate_normalizes_legacy_crypto_pulse_symbols():
    svc = DatabaseService(db_path=":memory:")
    svc._conn = svc._connect()
    svc._create_tables()

    svc._conn.execute(
        "INSERT INTO pulse_config (position, label, resolve, sec_type) VALUES (0, 'BTC', 'BTC.USD', '')"
    )
    svc._conn.execute(
        "INSERT INTO pulse_config (position, label, resolve, sec_type) VALUES (1, 'ETH', 'ETH.USD', '')"
    )
    svc._conn.commit()

    svc._migrate()

    rows = svc._fetchall(
        "SELECT label, resolve, sec_type FROM pulse_config ORDER BY position ASC"
    )
    assert rows == [
        {"label": "BTC", "resolve": "BTC", "sec_type": ""},
        {"label": "ETH", "resolve": "ETH", "sec_type": ""},
    ]
    svc._conn.close()


async def test_numbered_migration_preserves_data_backup_and_restart(tmp_path):
    path = tmp_path / "orbit.db"
    # Keep the old writer open: this data exists in WAL, not just the main file.
    with closing(sqlite3.connect(path)) as legacy:
        legacy.execute("PRAGMA journal_mode=WAL")
        legacy.executescript("""
            CREATE TABLE settings (
                key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT
            );
            INSERT INTO settings VALUES ('theme_mode', 'light', '2026-11-13');
            CREATE TABLE pulse_config (
                position INTEGER PRIMARY KEY, label TEXT NOT NULL,
                resolve TEXT NOT NULL, updated_at TEXT
            );
            INSERT INTO pulse_config VALUES (0, 'BTC', 'BTC.USD', '2026-11-13');
        """)
        svc = DatabaseService(str(path))
        await svc.initialize()
        backup_path = svc.migration_backup_path
        assert backup_path is not None
        with closing(sqlite3.connect(backup_path)) as backup:
            assert backup.execute("PRAGMA user_version").fetchone()[0] == 0
            assert backup.execute("SELECT resolve FROM pulse_config").fetchone()[0] == "BTC.USD"
            assert backup.execute("SELECT value FROM settings").fetchone()[0] == "light"
            assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert await svc.get_setting("theme_mode") == "light"
        assert (await svc.get_pulse_config())[0]["resolve"] == "BTC"
        assert (await svc.fetch_all("PRAGMA user_version"))[0]["user_version"] == 13
        tables = {row["name"] for row in await svc.fetch_all("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "trade_journal_entries" in tables
        assert "custom_themes" in tables
        indexes = {row["name"] for row in await svc.fetch_all("SELECT name FROM sqlite_master WHERE type='index'")}
        assert {
            "idx_engine_orders_plan",
            "idx_engine_events_plan_kind",
            "idx_engine_bindings_account",
            "idx_chart_plan_drafts_open",
        } <= indexes
        with pytest.raises(sqlite3.IntegrityError):
            await svc.execute(
                "INSERT INTO trigger_rules (name, timeframe, scan_interval_seconds) VALUES (?, ?, ?)",
                ("unscoped rule", "1D", 300),
            )
        await svc.close()
    reopened = DatabaseService(str(path))
    await reopened.initialize()
    assert reopened.migration_backup_path is None
    assert await reopened.get_setting("theme_mode") == "light"
    await reopened.close()
    # Recovery is performed on a separate copy, never over an active database.
    recovered_path = tmp_path / "recovered.db"
    with closing(sqlite3.connect(backup_path)) as backup:
        with closing(sqlite3.connect(recovered_path)) as recovered:
            backup.backup(recovered)
            assert recovered.execute("SELECT resolve FROM pulse_config").fetchone()[0] == "BTC.USD"
            assert recovered.execute("SELECT value FROM settings").fetchone()[0] == "light"


@pytest.mark.parametrize("failure", ["rehearsal", "application", "future_version"])
async def test_migration_failure_leaves_original_unchanged(tmp_path, monkeypatch, failure):
    path = tmp_path / "orbit.db"
    with closing(sqlite3.connect(path)) as original:
        original.executescript("CREATE TABLE keep (value TEXT); INSERT INTO keep VALUES ('saved');")
        if failure == "future_version":
            original.execute("PRAGMA user_version=99")
        original.commit()
        before = list(original.iterdump())
    baseline = DatabaseService._baseline_schema
    calls = 0

    def fail(conn):
        nonlocal calls
        calls += 1
        baseline(conn)
        conn.execute("UPDATE keep SET value='changed'")
        if failure == "rehearsal" or calls == 2:
            raise sqlite3.OperationalError("Injected migration failure")

    monkeypatch.setattr(DatabaseService, "_baseline_schema", staticmethod(fail))
    svc = DatabaseService(str(path))
    with pytest.raises(sqlite3.DatabaseError):
        await svc.initialize()
    assert svc._conn is None
    with closing(sqlite3.connect(path)) as original:
        assert list(original.iterdump()) == before
        assert original.execute("PRAGMA user_version").fetchone()[0] == (
            99 if failure == "future_version" else 0
        )
    if failure != "future_version":
        backups = list((tmp_path / "orbit.db.backups").glob("*.db"))
        assert len(backups) == 1
        with closing(sqlite3.connect(backups[0])) as backup:
            assert list(backup.iterdump()) == before


@pytest.mark.parametrize("failure_at", [None, 1, 2], ids=["success", "rehearsal", "application"])
def test_review_migration_recovers_version_four_wal(tmp_path, failure_at):
    path = tmp_path / "journal.db"
    old = (DatabaseService._baseline_schema, local_watchlists, broker_records, plan_engine)
    calls = 0

    def migration(conn):
        nonlocal calls
        calls += 1
        broker_positions(conn)
        if calls == failure_at:
            conn.execute("DELETE FROM settings")
            raise sqlite3.OperationalError("Injected migration 5 failure")

    with closing(sqlite3.connect(path, isolation_level=None)) as writer:
        writer.row_factory = sqlite3.Row
        migrate_database(writer, str(path), old)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("INSERT INTO settings (key, value) VALUES ('theme_mode', 'light')")
        writer.execute("INSERT INTO orbit_watchlists VALUES ('one', 'Example', 1)")
        writer.execute("""INSERT INTO broker_executions VALUES ('fill', '{"quantity":"1"}')""")
        before = list(writer.iterdump())
        backups = set(tmp_path.glob("journal.db.backups/*.db"))
        with closing(sqlite3.connect(path)) as source:
            if failure_at:
                with pytest.raises(sqlite3.OperationalError, match="Injected"):
                    migrate_database(source, str(path), (*old, migration))
                assert list(source.iterdump()) == before
            else:
                migrate_database(source, str(path), (*old, migration))
            assert source.execute("PRAGMA user_version").fetchone()[0] == (4 if failure_at else 5)
            assert source.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert source.execute("SELECT value FROM settings").fetchone()[0] == "light"
        backup_path, = set(tmp_path.glob("journal.db.backups/*.db")) - backups
        with closing(sqlite3.connect(backup_path)) as backup, closing(sqlite3.connect(tmp_path / "restore.db")) as restore:
            backup.backup(restore)
            assert restore.execute("PRAGMA user_version").fetchone()[0] == 4
            assert restore.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert list(restore.iterdump()) == before
