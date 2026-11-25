"""A point-in-time read of the durable journal, with no broker dependency."""
import json


class ReviewStore:
    async def review_records(self):
        def read():
            self._conn.execute("BEGIN")
            try:
                return self._read_review_tables()
            finally:
                self._conn.rollback()
        return await self._run_read(read)

    def _read_review_tables(self):
        return {
            "plans": self._review_payloads("SELECT payload FROM engine_plans ORDER BY id"),
            "revisions": self._review_payloads("SELECT payload FROM engine_revisions ORDER BY plan_id, revision"),
            "refs": self._fetchall("SELECT engine_orders.*, account_hash FROM engine_orders JOIN engine_bindings USING(plan_id)"),
            "events": self._review_payloads(
                "SELECT event_id, plan_id, kind, payload FROM engine_events ORDER BY rowid", keep_columns=True,
            ),
            "fills": self._read_broker_executions(),
            "unmatched": self._review_payloads(
                "SELECT id, payload FROM broker_position_changes ORDER BY id", keep_columns=True,
            ),
            "last_reconciled_at": self._fetchone(
                "SELECT MAX(observed_at) AS observed_at FROM broker_position_baselines",
            )["observed_at"],
        }

    def _review_payloads(self, query, *, keep_columns=False):
        return [{**row, "payload": json.loads(row["payload"])} if keep_columns else json.loads(row["payload"])
                for row in self._fetchall(query)]
