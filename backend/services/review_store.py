"""A point-in-time read of the durable journal and local bars, with no broker dependency."""
from __future__ import annotations

import json
from datetime import datetime, timezone


class ReviewStore:
    async def review_records(self, *, account_id: str | None = None, account_hash: str | None = None):
        def read():
            self._conn.execute("BEGIN")
            try:
                return self._read_review_tables(account_id=account_id, account_hash=account_hash)
            finally:
                self._conn.rollback()
        return await self._run_read(read)

    def _scoped_review_rows(self, account_id: str | None, account_hash: str) -> dict:
        bound_rows = self._fetchall("SELECT plan_id FROM engine_bindings WHERE account_hash = ?", (account_hash,))
        bound_ids = {row["plan_id"] for row in bound_rows}
        plans = [p for p in self._review_payloads("SELECT payload FROM engine_plans ORDER BY id") if p["id"] in bound_ids]
        revisions = [r for r in self._review_payloads("SELECT payload FROM engine_revisions ORDER BY plan_id, revision") if r["id"] in bound_ids]
        refs = self._fetchall(
            "SELECT engine_orders.*, account_hash FROM engine_orders JOIN engine_bindings USING(plan_id) WHERE account_hash = ?",
            (account_hash,),
        )
        events = [e for e in self._review_payloads(
            "SELECT event_id, plan_id, kind, payload FROM engine_events ORDER BY rowid", keep_columns=True,
        ) if e["plan_id"] in bound_ids]
        fills = [f for f in self._read_broker_executions() if account_id is not None and f.get("account") == account_id]
        changes = self._review_payloads("SELECT id, payload FROM broker_position_changes ORDER BY id", keep_columns=True)
        unmatched = [row for row in changes if row["payload"].get("account_hash") == account_hash]
        last_row = self._fetchone(
            "SELECT MAX(observed_at) AS observed_at FROM broker_position_baselines WHERE account_hash = ?", (account_hash,),
        )
        return {"plans": plans, "revisions": revisions, "refs": refs, "events": events,
                "fills": fills, "unmatched": unmatched, "last_row": last_row}

    def _unscoped_review_rows(self) -> dict:
        return {
            "plans": self._review_payloads("SELECT payload FROM engine_plans ORDER BY id"),
            "revisions": self._review_payloads("SELECT payload FROM engine_revisions ORDER BY plan_id, revision"),
            "refs": self._fetchall("SELECT engine_orders.*, account_hash FROM engine_orders JOIN engine_bindings USING(plan_id)"),
            "events": self._review_payloads(
                "SELECT event_id, plan_id, kind, payload FROM engine_events ORDER BY rowid", keep_columns=True,
            ),
            "fills": self._read_broker_executions(),
            "unmatched": self._review_payloads("SELECT id, payload FROM broker_position_changes ORDER BY id", keep_columns=True),
            "last_row": self._fetchone("SELECT MAX(observed_at) AS observed_at FROM broker_position_baselines"),
        }

    def _read_review_tables(self, *, account_id: str | None = None, account_hash: str | None = None):
        rows = self._scoped_review_rows(account_id, account_hash) if account_hash is not None else self._unscoped_review_rows()
        plans = rows.pop("plans")
        last_row = rows.pop("last_row")
        conids = sorted({int(p["draft"]["conid"]) for p in plans if p.get("draft", {}).get("conid")})
        return {
            "plans": plans,
            **rows,
            "journals": self._read_trade_journals(),
            "daily_bars": self._read_daily_bars_for_conids(conids),
            "last_reconciled_at": last_row["observed_at"] if last_row else None,
        }

    def _read_trade_journals(self) -> dict[str, dict]:
        rows = self._fetchall(
            "SELECT plan_id, tags_json, notes, market_posture, updated_at FROM trade_journal_entries"
        )
        return {
            row["plan_id"]: {
                "tags": json.loads(row["tags_json"]),
                "notes": row["notes"],
                "market_posture": row["market_posture"],
                "updated_at": row["updated_at"],
            }
            for row in rows
        }

    def _read_daily_bars_for_conids(self, conids: list[int]) -> dict[int, list[dict]]:
        if not conids:
            return {}
        placeholders = ",".join("?" for _ in conids)
        rows = self._fetchall(
            f"""SELECT conid, bar_date, ts_ms, open, high, low, close, volume
                FROM market_bars_daily
                WHERE conid IN ({placeholders})
                ORDER BY conid ASC, bar_date ASC""",
            tuple(conids),
        )
        grouped: dict[int, list[dict]] = {}
        for row in rows:
            grouped.setdefault(int(row["conid"]), []).append({
                "date": row["bar_date"],
                "t": row["ts_ms"],
                "o": row["open"],
                "h": row["high"],
                "l": row["low"],
                "c": row["close"],
                "v": row["volume"],
            })
        return grouped

    async def upsert_trade_journal(
        self,
        plan_id: str,
        *,
        account_hash: str,
        tags: list[str],
        notes: str,
        market_posture: str | None,
    ) -> dict | None:
        now = datetime.now(timezone.utc).isoformat()
        deduped = list(dict.fromkeys(tags))

        def _write() -> dict | None:
            assert self._conn is not None
            exists = self._fetchone(
                "SELECT 1 FROM engine_bindings WHERE plan_id = ? AND account_hash = ?",
                (plan_id, account_hash),
            )
            if not exists:
                return None
            with self._conn:
                self._conn.execute(
                    """INSERT INTO trade_journal_entries (plan_id, tags_json, notes, market_posture, updated_at)
                       VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(plan_id) DO UPDATE SET
                         tags_json=excluded.tags_json,
                         notes=excluded.notes,
                         market_posture=excluded.market_posture,
                         updated_at=excluded.updated_at""",
                    (plan_id, json.dumps(deduped), notes, market_posture, now),
                )
            return {
                "tags": deduped,
                "notes": notes,
                "market_posture": market_posture,
                "updated_at": now,
            }

        return await self._run_write(_write)

    def _review_payloads(self, query, *, keep_columns=False):
        return [{**row, "payload": json.loads(row["payload"])} if keep_columns else json.loads(row["payload"])
                for row in self._fetchall(query)]
