"""Plan persistence owned by DatabaseService and its existing connection lock."""
import json
import sqlite3
from datetime import datetime, timezone
from uuid import uuid4


class PlanConflict(ValueError):
    pass


class ChartDraftNotFound(ValueError):
    pass


class PlanStore:
    async def save_engine_plan(self, draft: dict, *, plan_id=None, based_on=None, now=None):
        return (await self.save_engine_plans_atomic([(plan_id or str(uuid4()), based_on, draft)], now=now))[0]

    async def save_engine_plans_atomic(self, changes, *, now=None):
        """Accept all immutable revisions or none, under the existing DB lock."""
        timestamp = (now or datetime.now(timezone.utc)).isoformat()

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
                        if original.get("paper_only"):
                            draft = {**draft, "paper_only": True}
                    if previous and self._fetchone("SELECT 1 FROM engine_orders WHERE plan_id=? AND submitted=1", (plan_id,)):
                        raise PlanConflict("Submitted plans require a validated live-change workflow")
                    revision = previous["revision"] + 1 if previous else 1
                    records.append(_write_plan_revision(conn, plan_id, revision, draft, timestamp))
                conn.commit()
                return records
            except (sqlite3.Error, ValueError):
                conn.rollback()
                raise
        return await self._run_write(write)

    async def chart_plan_drafts(self) -> list[dict]:
        rows = await self._run_read(lambda: self._fetchall(
            "SELECT payload FROM chart_plan_drafts WHERE finalized=0 ORDER BY rowid DESC"
        ))
        return [json.loads(row["payload"])["draft"] for row in rows]

    async def discard_chart_plan_draft(self, draft_id: str, revision: int) -> None:
        def write():
            with self._conn:
                self._conn.execute("BEGIN IMMEDIATE")
                self._discard_chart_plan_draft(draft_id, revision)

        await self._run_write(write)

    def _discard_chart_plan_draft(self, draft_id: str, revision: int) -> None:
        row = self._fetchone("SELECT revision, payload, finalized FROM chart_plan_drafts WHERE id=?", (draft_id,))
        if row is None:
            raise ChartDraftNotFound("This working draft no longer exists.")
        if row["revision"] != revision:
            raise PlanConflict("This draft changed. Review the latest version before discarding it.")
        if row["finalized"]:
            if json.loads(row["payload"]).get("status") == "discarded":
                return
            raise PlanConflict("This plan has already been verified and cannot be discarded as a working draft.")
        self._conn.execute(
            "UPDATE chart_plan_drafts SET payload=?, finalized=1 WHERE id=? AND revision=? AND finalized=0",
            (json.dumps({"status": "discarded"}), draft_id, revision),
        )

    async def save_chart_plan_draft(self, draft_id, based_on, fields, verified_plan, reason) -> dict:
        def write():
            conn = self._conn
            try:
                conn.execute("BEGIN IMMEDIATE")
                result = self._write_chart_plan_draft(draft_id, based_on, fields, verified_plan, reason)
                conn.commit()
                return result
            except (sqlite3.Error, ValueError):
                conn.rollback()
                raise
        return await self._run_write(write)

    def _write_chart_plan_draft(self, draft_id, based_on, fields, verified_plan, reason) -> dict:
        conn = self._conn
        row = self._fetchone("SELECT revision, payload, finalized FROM chart_plan_drafts WHERE id=?", (draft_id,))
        if row:
            previous = json.loads(row["payload"])
            if previous.get("status") == "discarded":
                raise PlanConflict("This working draft was discarded. Start a new draft to save again.")
            original_fields = {"paperOnly": False, **previous["draft"]["fields"]}
            fields = {"paperOnly": False, **fields}
            if original_fields["paperOnly"] != fields["paperOnly"]:
                raise PlanConflict("Start a new draft to change its paper-only setting.")
            if row["finalized"] or row["revision"] != based_on:
                if original_fields == fields:
                    return {key: value for key, value in previous.items() if key != "draft" or not row["finalized"]}
                raise PlanConflict("This draft changed. Reopen it from Plans before saving again.")
            if original_fields["conid"] != fields["conid"]:
                raise PlanConflict("Start a new draft to change stocks.")
        elif based_on is not None or self._fetchone("SELECT 1 FROM engine_plans WHERE id=?", (draft_id,)):
            raise PlanConflict("This draft is no longer available.")

        revision = row["revision"] + 1 if row else 1
        draft = {"id": draft_id, "revision": revision, "fields": fields, "reason": reason}
        if verified_plan is not None:
            stamp = datetime.now(timezone.utc).isoformat()
            plan = _write_plan_revision(conn, draft_id, 1, verified_plan, stamp)
            result = {"status": "verified", "plan": plan}
        else:
            result = {"status": "working", "draft": draft, "reason": reason}
        conn.execute(
            "INSERT INTO chart_plan_drafts VALUES (?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
            "revision=excluded.revision, payload=excluded.payload, finalized=excluded.finalized",
            (draft_id, revision, json.dumps({**result, "draft": draft}, allow_nan=False), int(verified_plan is not None)),
        )
        return result

    async def engine_plan(self, plan_id):
        row = await self._run_read(lambda: self._fetchone("SELECT payload FROM engine_plans WHERE id=?", (plan_id,)))
        return json.loads(row["payload"]) if row else None

    async def engine_plan_review_bindings(self, plan_ids: list[str]) -> dict[str, str]:
        if not plan_ids:
            return {}
        placeholders = ", ".join("?" for _ in plan_ids)
        rows = await self._run_read(lambda: self._fetchall(
            f"SELECT plan_id, account_hash FROM engine_bindings WHERE plan_id IN ({placeholders})",
            tuple(plan_ids),
        ))
        return {row["plan_id"]: row["account_hash"] for row in rows}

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

    async def register_engine_exit_order(self, plan_id, revision, leg):
        def write():
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                if not self._fetchone("SELECT 1 FROM engine_bindings WHERE plan_id=?", (plan_id,)):
                    raise PlanConflict("Plan has no broker account binding")
                self._conn.execute(
                    "INSERT INTO engine_orders VALUES (?, ?, ?, ?, 1) "
                    "ON CONFLICT(order_ref) DO UPDATE SET payload=excluded.payload, submitted=1",
                    (leg["order_ref"], plan_id, revision, json.dumps(leg, allow_nan=False)),
                )
                self._conn.commit()
            except (sqlite3.Error, ValueError):
                self._conn.rollback()
                raise
        await self._run_write(write)

    async def engine_plan_orders(self, plan_id):
        return await self._run_read(lambda: self._fetchall(
            "SELECT order_ref, plan_id, revision, payload, submitted FROM engine_orders WHERE plan_id=? ORDER BY order_ref",
            (plan_id,),
        ))

    def _read_all_engine_orders_by_plan(self) -> dict[str, list[dict]]:
        grouped: dict[str, list[dict]] = {}
        rows = self._fetchall(
            "SELECT order_ref, plan_id, revision, payload, submitted "
            "FROM engine_orders ORDER BY plan_id, order_ref"
        )
        for row in rows:
            grouped.setdefault(row["plan_id"], []).append(row)
        return grouped

    async def all_engine_orders_by_plan(self) -> dict[str, list[dict]]:
        return await self._run_read(self._read_all_engine_orders_by_plan)

    def _read_all_engine_events_by_plan(self) -> dict[str, list[dict]]:
        grouped: dict[str, list[dict]] = {}
        rows = self._fetchall(
            "SELECT event_id, plan_id, kind, payload FROM engine_events ORDER BY rowid"
        )
        for row in rows:
            grouped.setdefault(row["plan_id"], []).append({**row, "payload": json.loads(row["payload"])})
        return grouped

    async def all_engine_events_by_plan(self) -> dict[str, list[dict]]:
        return await self._run_read(self._read_all_engine_events_by_plan)

    async def all_engine_orders_and_events(self) -> tuple[dict[str, list[dict]], dict[str, list[dict]]]:
        def read():
            return self._read_all_engine_orders_by_plan(), self._read_all_engine_events_by_plan()

        return await self._run_read(read)

    async def option_exit_records(self, plan_id: str) -> list[dict]:
        rows = await self._run_read(lambda: self._fetchall(
            "SELECT payload FROM engine_events WHERE plan_id=? AND kind='option_exit_claim' ORDER BY rowid DESC",
            (plan_id,),
        ))
        return [json.loads(row["payload"]) for row in rows]

    async def claim_option_exit(self, plan_id, revision, record, leg):
        order_ref = record["order_ref"]
        event_id = f"option-exit:{order_ref}"

        def write():
            with self._conn:
                self._conn.execute("BEGIN IMMEDIATE")
                previous = self._fetchone("SELECT payload FROM engine_events WHERE event_id=?", (event_id,))
                if previous:
                    return False, json.loads(previous["payload"])
                plan = self._fetchone(
                    "SELECT revision, account_hash FROM engine_plans JOIN engine_bindings "
                    "ON engine_plans.id=engine_bindings.plan_id WHERE engine_plans.id=?", (plan_id,),
                )
                if not plan or plan["revision"] != revision or plan["account_hash"] != record["account_hash"]:
                    raise PlanConflict("Plan revision or account binding changed. Preview again.")
                active = self._fetchone(
                    "SELECT 1 FROM engine_events WHERE plan_id=? AND kind='option_exit_claim' "
                    "AND json_extract(payload, '$.status') NOT IN ('filled','canceled','not_sent')", (plan_id,),
                )
                if active:
                    raise PlanConflict("An option exit is pending. Check its broker status first.")
                self._conn.execute("INSERT INTO engine_orders VALUES (?, ?, ?, ?, 1)",
                                   (order_ref, plan_id, revision, json.dumps(leg, allow_nan=False)))
                self._conn.execute("INSERT INTO engine_events VALUES (?, ?, 'option_exit_claim', ?)",
                                   (event_id, plan_id, json.dumps(record, allow_nan=False)))
                return True, record

        return await self._run_write(write)

    async def update_option_exit(self, order_ref: str, changes: dict) -> dict:
        event_id = f"option-exit:{order_ref}"

        def write():
            with self._conn:
                self._conn.execute("BEGIN IMMEDIATE")
                row = self._fetchone("SELECT payload FROM engine_events WHERE event_id=?", (event_id,))
                if row is None:
                    raise KeyError("Option exit claim not found")
                current = json.loads(row["payload"])
                if current["status"] in {"filled", "canceled", "not_sent"}:
                    return current
                updated = {**current, **changes}
                self._conn.execute("UPDATE engine_events SET payload=? WHERE event_id=?",
                                   (json.dumps(updated, allow_nan=False), event_id))
                return updated

        return await self._run_write(write)

    async def reserve_option_exit_cancel(self, order_ref: str) -> bool:
        event_id = f"option-exit:{order_ref}"

        def write():
            with self._conn:
                self._conn.execute("BEGIN IMMEDIATE")
                result = self._conn.execute(
                    "UPDATE engine_events SET payload=json_set(payload, '$.cancel_requested', json('true'), "
                    "'$.status', 'cancel_pending') WHERE event_id=? AND kind='option_exit_claim' "
                    "AND json_extract(payload, '$.status') IN ('working','partially_filled') "
                    "AND coalesce(json_extract(payload, '$.cancel_requested'), 0)=0", (event_id,),
                )
                return result.rowcount == 1

        return await self._run_write(write)

    async def engine_plan_events(self, plan_id):
        rows = await self._run_read(lambda: self._fetchall(
            "SELECT event_id, plan_id, kind, payload FROM engine_events WHERE plan_id=? ORDER BY rowid",
            (plan_id,),
        ))
        return [{**row, "payload": json.loads(row["payload"])} for row in rows]

    async def engine_submission_event(self, plan_id: str, revision: int, idempotency_key: str) -> dict | None:
        row = await self._run_read(lambda: self._fetchone(
            "SELECT payload FROM engine_events WHERE event_id=? AND plan_id=? AND kind='submission'",
            (f"submit:{plan_id}:{revision}:{idempotency_key}", plan_id),
        ))
        return json.loads(row["payload"]) if row else None

    async def claim_engine_submission(self, plan_id, revision, legs, account_hash, idempotency_key):
        """Durably reserve submission before touching IBKR so retries/crashes cannot duplicate orders."""
        event_id = f"submit:{plan_id}:{revision}:{idempotency_key}"

        def write():
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                current = self._fetchone("SELECT revision FROM engine_plans WHERE id=?", (plan_id,))
                if not current or current["revision"] != revision:
                    raise PlanConflict("Stale plan revision")
                binding = self._fetchone("SELECT account_hash FROM engine_bindings WHERE plan_id=?", (plan_id,))
                if binding and binding["account_hash"] != account_hash:
                    raise PlanConflict("Plan belongs to a different paper account")
                existing_same = self._fetchone("SELECT payload FROM engine_events WHERE event_id=?", (event_id,))
                if existing_same:
                    self._conn.commit()
                    return {"action": "existing", "event_id": event_id, "event": json.loads(existing_same["payload"])}
                prior_events = self._fetchall(
                    "SELECT payload FROM engine_events WHERE plan_id=? AND kind='submission'",
                    (plan_id,),
                )
                for row in prior_events:
                    status = json.loads(row["payload"]).get("status")
                    if status in {"in_flight", "submitted", "interrupted", "reconciled_submitted"}:
                        raise PlanConflict("This plan already has a broker submission; reconcile its status or create a new plan")
                if self._fetchone("SELECT 1 FROM engine_orders WHERE plan_id=? AND submitted=1", (plan_id,)):
                    raise PlanConflict("This plan already has submitted broker orders; reconcile its status")
                self._conn.execute("INSERT OR IGNORE INTO engine_bindings VALUES (?, ?)", (plan_id, account_hash))
                for leg in legs:
                    previous = self._fetchone("SELECT payload FROM engine_orders WHERE order_ref=?", (leg["order_ref"],))
                    if previous and json.loads(previous["payload"]) != leg:
                        raise PlanConflict("Order package changed; accept a new plan revision")
                    self._conn.execute(
                        "INSERT INTO engine_orders VALUES (?, ?, ?, ?, 1) "
                        "ON CONFLICT(order_ref) DO UPDATE SET submitted=1",
                        (leg["order_ref"], plan_id, revision, json.dumps(leg, allow_nan=False)),
                    )
                payload = {
                    "status": "in_flight",
                    "revision": revision,
                    "idempotency_key": idempotency_key,
                    "order_refs": [leg["order_ref"] for leg in legs],
                    "legs": legs,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                }
                self._conn.execute(
                    "INSERT INTO engine_events VALUES (?, ?, ?, ?)",
                    (event_id, plan_id, "submission", json.dumps(payload, allow_nan=False)),
                )
                self._conn.commit()
                return {"action": "claimed", "event_id": event_id, "event": payload}
            except (sqlite3.Error, ValueError):
                self._conn.rollback()
                raise

        return await self._run_write(write)

    async def finalize_engine_submission(self, event_id, plan_id, revision, status, update, *, release_orders=False):
        def write():
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                row = self._fetchone("SELECT payload FROM engine_events WHERE event_id=?", (event_id,))
                if row is None:
                    raise KeyError("Submission event not found")
                payload = {**json.loads(row["payload"]), **update, "status": status,
                           "updated_at": datetime.now(timezone.utc).isoformat()}
                self._conn.execute(
                    "UPDATE engine_events SET payload=? WHERE event_id=?",
                    (json.dumps(payload, allow_nan=False), event_id),
                )
                if release_orders:
                    self._conn.execute(
                        "UPDATE engine_orders SET submitted=0 WHERE plan_id=? AND revision=?",
                        (plan_id, revision),
                    )
                self._conn.commit()
                return payload
            except (sqlite3.Error, KeyError, ValueError):
                self._conn.rollback()
                raise

        return await self._run_write(write)

    async def record_engine_event(self, event_id, plan_id, kind, payload):
        encoded = json.dumps(payload, allow_nan=False)

        def write():
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                self._conn.execute(
                    "INSERT OR IGNORE INTO engine_events VALUES (?, ?, ?, ?)",
                    (event_id, plan_id, kind, encoded),
                )
                self._conn.commit()
            except sqlite3.Error:
                self._conn.rollback()
                raise

        await self._run_write(write)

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



def _write_plan_revision(conn, plan_id, revision, draft, timestamp) -> dict:
    record = {"id": plan_id, "revision": revision, "draft": draft, "created_at": timestamp}
    encoded = json.dumps(record, allow_nan=False)
    conn.execute("INSERT INTO engine_revisions VALUES (?, ?, ?)", (plan_id, revision, encoded))
    conn.execute(
        "INSERT INTO engine_plans VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
        "revision=excluded.revision, payload=excluded.payload",
        (plan_id, revision, encoded),
    )
    return record
