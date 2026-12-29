"""Adversarial tests for the 4-layer read-only NL-to-SQL defense."""
from __future__ import annotations

import pytest

from domain.sql_guard import SqlGuardError, validate_readonly_sql
from services.analytics_snapshot import AnalyticsSnapshotStore
from services.analytics_sql_runner import SqlExecutionError, run_readonly_analytics_sql
from services.db import DatabaseService


@pytest.mark.parametrize("bad_sql", [
    "",
    "DELETE FROM review_trades",
    "UPDATE review_trades SET realized_r = 10",
    "INSERT INTO review_trades (plan_id) VALUES ('x')",
    "DROP TABLE review_trades",
    "PRAGMA table_info(review_trades)",
    "ATTACH DATABASE ':memory:' AS other",
    "SELECT * FROM review_trades; DROP TABLE review_trades",
    "SELECT * FROM sqlite_master",
    "SELECT * FROM settings",
    "SELECT * FROM main.review_trades",
    "SELECT load_extension('evil') FROM review_trades",
    "SELECT randomblob(1000000) FROM review_trades",
])
def test_layer1_sqlglot_blocks_unsafe_sql(bad_sql):
    with pytest.raises(SqlGuardError):
        validate_readonly_sql(bad_sql)


def test_layer1_allows_select_cte_and_enforces_limit():
    sql = """
    WITH closed AS (
        SELECT playbook, realized_r FROM review_trades WHERE status = 'closed'
    )
    SELECT playbook, AVG(realized_r) AS avg_r FROM closed GROUP BY playbook
    """
    normalized = validate_readonly_sql(sql, max_rows=200)
    assert "LIMIT 200" in normalized.upper()

    capped = validate_readonly_sql("SELECT symbol FROM review_trades LIMIT 9999", max_rows=200)
    assert "LIMIT 200" in capped.upper()

    kept = validate_readonly_sql("SELECT symbol FROM review_trades LIMIT 10", max_rows=200)
    assert "LIMIT 10" in kept.upper()


@pytest.mark.asyncio
async def test_layers_2_to_4_execute_readonly_and_redact_usd(tmp_path):
    db = DatabaseService(":memory:")
    await db.initialize()
    await db.upsert_agent_debrief(
        account_hash="acct-1",
        session_date="2026-12-18",
        status="answered",
        content="Clean day.",
        metrics={"closed_trades": 3, "followed_plan_count": 3, "deviated_count": 0, "average_r": "1.25", "net_realized_usd": "600.00"},
        checks=[],
    )
    snap = AnalyticsSnapshotStore(str(tmp_path / "analytics.db"))
    try:
        path = await snap.refresh_if_needed(db, include_usd=False)
        res = await run_readonly_analytics_sql(
            path,
            "SELECT session_date, closed_trades, average_r, net_realized_usd FROM review_debriefs",
        )
        assert res.row_count == 1
        assert res.rows[0]["session_date"] == "2026-12-18"
        assert res.rows[0]["average_r"] == 1.25
        assert res.rows[0]["net_realized_usd"] is None

        # Layer 3: set_authorizer blocks recursive CTEs before execution.
        recursive = """
        WITH RECURSIVE cnt AS (
            SELECT 1 AS x UNION ALL SELECT x + 1 FROM cnt WHERE x < 100
        )
        SELECT COUNT(*) AS n FROM cnt
        """
        with pytest.raises(SqlExecutionError, match="not authorized"):
            await run_readonly_analytics_sql(path, recursive)

        # Layer 4: progress handler aborts queries exceeding the step/time budget.
        with pytest.raises(SqlExecutionError, match="timed out"):
            await run_readonly_analytics_sql(
                path,
                "SELECT session_date FROM review_debriefs",
                timeout_seconds=0.0,
                max_steps=0,
            )
    finally:
        await db.close()
