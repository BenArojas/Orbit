"""SQLite broker records persistence."""
import json

class DbBrokerRecords:
    async def record_broker_execution(self, execution_id: str, payload: dict) -> None:
        await self.execute(
            "INSERT INTO broker_executions VALUES (?, ?) "
            "ON CONFLICT(execution_id) DO UPDATE SET payload_json=excluded.payload_json",
            (execution_id, json.dumps(payload, allow_nan=False)),
        )

    async def record_broker_commission(self, execution_id: str, payload: dict) -> None:
        await self.execute(
            "INSERT INTO broker_commissions VALUES (?, ?) "
            "ON CONFLICT(execution_id) DO UPDATE SET payload_json=excluded.payload_json",
            (execution_id, json.dumps(payload, allow_nan=False)),
        )

    async def broker_executions(self) -> list[dict]:
        return await self._run_read(self._read_broker_executions)

    def _read_broker_executions(self) -> list[dict]:
        rows = self._fetchall(
            "SELECT e.payload_json, c.payload_json AS commission_json "
            "FROM broker_executions e LEFT JOIN broker_commissions c USING (execution_id)"
        )
        return [{**json.loads(row["payload_json"]),
                 "commission": json.loads(row["commission_json"]) if row["commission_json"] else None,
                 "ownership": "unmatched"}
                for row in rows]
