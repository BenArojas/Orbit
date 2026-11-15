"""Plan persistence owned by DatabaseService and its existing connection lock."""
import json
import sqlite3
from datetime import datetime, timezone
from uuid import uuid4


class PlanConflict(ValueError):
    pass


class PlanStore:
    async def save_engine_plan(self, draft: dict, *, plan_id=None, based_on=None):
        return (await self.save_engine_plans_atomic([(plan_id or str(uuid4()), based_on, draft)]))[0]

    async def save_engine_plans_atomic(self, changes):
        """Accept all immutable revisions or none, under the existing DB lock."""
        def write():
            conn = self._conn
            try:
                conn.execute("BEGIN IMMEDIATE")
                records = []
                for plan_id, based_on, draft in changes:
                    previous = self._fetchone("SELECT revision, payload FROM engine_plans WHERE id=?", (plan_id,))
                    if (previous is None and based_on is not None) or (previous and previous["revision"] != based_on):
                        raise PlanConflict("The plan changed; review and accept its latest revision")
                    if previous:
                        original = json.loads(previous["payload"])["draft"]
                        if any(original.get(key) != draft.get(key) for key in ("conid", "instrument")):
                            raise PlanConflict("Create a new plan to change its instrument")
                    if previous and self._fetchone("SELECT 1 FROM engine_orders WHERE plan_id=? AND submitted=1", (plan_id,)):
                        raise PlanConflict("Submitted plans require a validated live-change workflow")
                    revision = previous["revision"] + 1 if previous else 1
                    record = {"id": plan_id, "revision": revision, "draft": draft,
                              "created_at": datetime.now(timezone.utc).isoformat()}
                    encoded = json.dumps(record, allow_nan=False)
                    conn.execute("INSERT INTO engine_revisions VALUES (?, ?, ?)", (plan_id, revision, encoded))
                    conn.execute("INSERT INTO engine_plans VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE SET revision=excluded.revision, payload=excluded.payload", (plan_id, revision, encoded))
                    records.append(record)
                conn.commit()
                return records
            except (sqlite3.Error, ValueError):
                conn.rollback()
                raise
        return await self._run_write(write)

    async def engine_plan(self, plan_id):
        row = await self._run_read(lambda: self._fetchone("SELECT payload FROM engine_plans WHERE id=?", (plan_id,)))
        return json.loads(row["payload"]) if row else None

    async def engine_plans(self):
        rows = await self._run_read(lambda: self._fetchall("SELECT payload FROM engine_plans ORDER BY id"))
        return [json.loads(r["payload"]) for r in rows]

    async def engine_revisions(self, plan_id):
        rows = await self._run_read(lambda: self._fetchall("SELECT payload FROM engine_revisions WHERE plan_id=? ORDER BY revision", (plan_id,)))
        return [json.loads(r["payload"]) for r in rows]

    async def register_engine_orders(self, plan_id, revision, legs, account_hash):
        def write():
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                current = self._fetchone("SELECT revision FROM engine_plans WHERE id=?", (plan_id,))
                if not current or current["revision"] != revision:
                    raise PlanConflict("Stale plan revision")
                binding = self._fetchone("SELECT account_hash FROM engine_bindings WHERE plan_id=?", (plan_id,))
                if binding and binding["account_hash"] != account_hash:
                    raise PlanConflict("Plan belongs to a different paper account")
                self._conn.execute("INSERT OR IGNORE INTO engine_bindings VALUES (?, ?)", (plan_id, account_hash))
                for leg in legs:
                    previous = self._fetchone("SELECT payload FROM engine_orders WHERE order_ref=?", (leg["order_ref"],))
                    if previous and json.loads(previous["payload"]) != leg:
                        raise PlanConflict("Order package changed; accept a new plan revision")
                    self._conn.execute("INSERT OR IGNORE INTO engine_orders VALUES (?, ?, ?, ?, 0)",
                                       (leg["order_ref"], plan_id, revision, json.dumps(leg)))
                self._conn.commit()
            except (sqlite3.Error, ValueError):
                self._conn.rollback()
                raise
        await self._run_write(write)

    async def engine_order_refs(self):
        return await self._run_read(lambda: self._fetchall("SELECT engine_orders.*, account_hash FROM engine_orders JOIN engine_bindings USING(plan_id)"))

    async def record_engine_reconciliation(self, states, cooldown_until, open_refs=()):
        def write():
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                for ref in open_refs:
                    self._conn.execute("UPDATE engine_orders SET submitted=1 WHERE order_ref=?", (ref,))
                for state in states:
                    self._conn.execute("INSERT INTO engine_trades VALUES (?, ?) ON CONFLICT(plan_id) DO UPDATE SET payload=excluded.payload", (state["plan_id"], json.dumps(state)))
                    for execution in state["executions"]:
                        self._conn.execute("INSERT OR IGNORE INTO engine_events VALUES (?, ?, ?, ?)",
                            (execution["execution_id"], state["plan_id"], "execution", json.dumps(execution)))
                        self._conn.execute("UPDATE engine_orders SET submitted=1 WHERE order_ref=?", (execution["order_ref"],))
                if cooldown_until:
                    self._conn.execute("UPDATE engine_guard_state SET cooldown_until=MAX(COALESCE(cooldown_until,''), ?) WHERE id=1", (cooldown_until,))
                self._conn.commit()
            except sqlite3.Error:
                self._conn.rollback()
                raise
        await self._run_write(write)

    async def engine_cooldown(self):
        row = await self._run_read(lambda: self._fetchone("SELECT cooldown_until FROM engine_guard_state WHERE id=1"))
        return row["cooldown_until"]
