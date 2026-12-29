"""SQLite persistence mixin for durable End-of-Day agent debriefs."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any


class DbAgentDebriefs:
    """Stores and retrieves generated EOD debriefs for local RAG & Review."""

    async def upsert_agent_debrief(
        self,
        *,
        account_hash: str,
        session_date: str,
        status: str,
        content: str,
        metrics: dict[str, Any],
        checks: list[dict[str, Any]],
    ) -> dict[str, Any]:
        debrief_id = f"{account_hash}:{session_date}"
        now = datetime.now(timezone.utc).isoformat()
        params = (
            debrief_id,
            account_hash,
            session_date,
            status,
            content,
            json.dumps(metrics, default=str),
            json.dumps(checks, default=str),
            now,
            now,
        )

        def _write() -> dict[str, Any]:
            assert self._conn is not None
            with self._conn:
                self._conn.execute(
                    """INSERT INTO agent_debriefs
                       (id, account_hash, session_date, status, content,
                        metrics_json, checks_json, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(account_hash, session_date) DO UPDATE SET
                         status=excluded.status,
                         content=excluded.content,
                         metrics_json=excluded.metrics_json,
                         checks_json=excluded.checks_json,
                         updated_at=excluded.updated_at""",
                    params,
                )
            return {
                "id": debrief_id,
                "account_hash": account_hash,
                "session_date": session_date,
                "status": status,
                "content": content,
                "metrics": metrics,
                "checks": checks,
                "updated_at": now,
            }

        return await self._run_write(_write)

    async def list_agent_debriefs(
        self,
        *,
        account_hash: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        def _read() -> list[dict[str, Any]]:
            if account_hash is not None:
                rows = self._fetchall(
                    """SELECT id, account_hash, session_date, status, content,
                              metrics_json, checks_json, created_at, updated_at
                       FROM agent_debriefs
                       WHERE account_hash = ?
                       ORDER BY session_date DESC
                       LIMIT ?""",
                    (account_hash, int(limit)),
                )
            else:
                rows = self._fetchall(
                    """SELECT id, account_hash, session_date, status, content,
                              metrics_json, checks_json, created_at, updated_at
                       FROM agent_debriefs
                       ORDER BY session_date DESC
                       LIMIT ?""",
                    (int(limit),),
                )
            return [
                {
                    "id": row["id"],
                    "account_hash": row["account_hash"],
                    "session_date": row["session_date"],
                    "status": row["status"],
                    "content": row["content"],
                    "metrics": json.loads(row["metrics_json"]),
                    "checks": json.loads(row["checks_json"]),
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                }
                for row in rows
            ]

        return await self._run_read(_read)
