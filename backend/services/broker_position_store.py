"""Atomically advance the position baseline and store unexplained movement."""
import json

from domain.position_reconciliation import unexplained_positions


class BrokerPositionStore:
    async def record_broker_positions(self, account_hash, account, observed_at, positions):
        def write():
            with self._conn:
                self._conn.execute("BEGIN IMMEDIATE")
                baseline = self._fetchone(
                    "SELECT * FROM broker_position_baselines WHERE account_hash=?", (account_hash,),
                )
                if baseline and baseline["observed_at"] >= observed_at:
                    return
                records = self._fetchall("SELECT payload_json FROM broker_executions")
                fills = [json.loads(record["payload_json"]) for record in records]
                fills = [fill for fill in fills if fill.get("account") == account]
                if baseline:
                    changes = unexplained_positions(
                        json.loads(baseline["payload"]), positions, fills,
                        set(json.loads(baseline["executions"])), baseline["observed_at"], observed_at,
                    )
                    self._conn.executemany(
                        "INSERT INTO broker_position_changes (payload) VALUES (?)",
                        [(json.dumps({**change, "account_hash": account_hash}),) for change in changes],
                    )
                self._conn.execute(
                    "INSERT INTO broker_position_baselines VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(account_hash) DO UPDATE SET observed_at=excluded.observed_at, "
                    "payload=excluded.payload, executions=excluded.executions",
                    (account_hash, observed_at, json.dumps(positions),
                     json.dumps([fill["execution_id"] for fill in fills])),
                )
        await self._run_write(write)
