"""SQLite setup plans persistence."""
import sqlite3
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from services.setup_evidence import US_EXTENDED, US_RTH, evidence_is_current, setup_timestamps

_ET = ZoneInfo("America/New_York")

class DbSetupPlans:
    def _insert_setup_plan_rule(
        self,
        *,
        plan_id: int,
        owner_account_id: str,
        account_mode: str,
        conid: int,
        symbol: str,
        setup_type: str,
        timeframe: str,
        scan_interval_seconds: int,
        conditions: list[dict],
        invalidation_condition: dict | None,
    ) -> int:
        assert self._conn is not None
        cur = self._conn.execute(
            """INSERT INTO trigger_rules
               (name, watchlist_name, conid, symbol, template_id, ibkr_mirror_target,
                timeframe, scan_interval_seconds, enabled, setup_plan_id,
                owner_account_id, account_mode)
               VALUES (?, NULL, ?, ?, NULL, NULL, ?, ?, 1, ?, ?, ?)""",
            (f"{symbol} {setup_type}", conid, symbol, timeframe,
             scan_interval_seconds, plan_id, owner_account_id, account_mode),
        )
        rule_id = int(cur.lastrowid)
        self._replace_setup_rule_conditions(rule_id, conditions, invalidation_condition)
        self._save_rule_revision(rule_id, 1)
        return rule_id

    def _replace_setup_rule_conditions(
        self, rule_id: int, conditions: list[dict], invalidation_condition: dict | None
    ) -> None:
        assert self._conn is not None
        self._conn.execute("DELETE FROM trigger_conditions WHERE rule_id=?", (rule_id,))
        rows = [({**c, "is_invalidation_condition": 0}) for c in conditions]
        if invalidation_condition is not None:
            rows.append({**invalidation_condition, "is_invalidation_condition": 1})
        for idx, condition in enumerate(rows):
            self._conn.execute(
                """INSERT INTO trigger_conditions
                   (rule_id, order_index, indicator, condition, threshold,
                    news_candle_method, is_invalidation_condition)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (rule_id, idx, condition["indicator"], condition["condition"],
                 condition.get("threshold"), condition.get("news_candle_method"),
                 condition["is_invalidation_condition"]),
            )

    def _setup_plan_summary(self, row: sqlite3.Row | dict) -> dict:
        import json as _json

        plan = dict(row)
        rule = None
        if plan["rule_id"] is not None:
            rule = self._fetchone(
                "SELECT id, revision, enabled, timeframe, scan_interval_seconds "
                "FROM trigger_rules WHERE id=? AND setup_plan_id=?",
                (plan["rule_id"], plan["id"]),
            )
            if rule is not None:
                all_conditions = self._read_conditions(rule["id"])
                rule["conditions"] = [
                    {k: v for k, v in condition.items() if k != "is_invalidation_condition"}
                    for condition in all_conditions
                    if not condition["is_invalidation_condition"]
                ]
                rule["invalidation_condition"] = next(
                    (
                        {k: v for k, v in condition.items() if k != "is_invalidation_condition"}
                        for condition in all_conditions
                        if condition["is_invalidation_condition"]
                    ),
                    None,
                )
                rule["enabled"] = bool(rule["enabled"])

        invalidation_condition = plan.pop("invalidation_condition_json")
        plan["invalidation_condition"] = (
            _json.loads(invalidation_condition) if invalidation_condition else None
        )
        latest = None
        if rule is not None:
            latest = self._fetchone(
                """SELECT * FROM rule_evaluations
                   WHERE plan_id=? AND rule_id=? AND plan_revision=? AND rule_revision=?
                   ORDER BY id DESC LIMIT 1""",
                (plan["id"], rule["id"], plan["revision"], rule["revision"]),
            )
        if latest is not None:
            latest["condition_values"] = _json.loads(latest["condition_values"])
            setup_timestamps(latest)

        count = 0
        if rule is not None:
            count = self._fetchone(
                """SELECT COUNT(*) AS n FROM rule_evaluations
                   WHERE plan_id=? AND rule_id=? AND plan_revision=? AND rule_revision=?
                     AND (outcome='matched' OR invalidation_outcome='matched')
                     AND reviewed_at IS NULL""",
                (plan["id"], rule["id"], plan["revision"], rule["revision"]),
            )["n"]

        review = None
        if count:
            review = self._fetchone(
                """SELECT * FROM rule_evaluations
                   WHERE plan_id=? AND rule_id=? AND plan_revision=? AND rule_revision=?
                     AND (outcome='matched' OR invalidation_outcome='matched')
                     AND reviewed_at IS NULL
                   ORDER BY CASE WHEN invalidation_outcome='matched' THEN 0 ELSE 1 END,
                            id DESC LIMIT 1""",
                (plan["id"], rule["id"], plan["revision"], rule["revision"]),
            )
            review["condition_values"] = _json.loads(review["condition_values"])
            setup_timestamps(review)

        due_at = None
        if plan["monitoring_mode"] == "manual" or plan["lifecycle"] == "archived":
            health = "not_monitored"
        elif latest is None:
            health = "not_checked"
        else:
            try:
                checked_at = datetime.fromisoformat(latest["checked_at"].replace("Z", "+00:00"))
                if checked_at.tzinfo is None:
                    checked_at = checked_at.replace(tzinfo=timezone.utc)
                due = checked_at.astimezone(timezone.utc) + timedelta(
                    seconds=int(rule["scan_interval_seconds"])
                )
                due_at = due.isoformat()
                if datetime.now(timezone.utc) >= due:
                    health = "overdue"
                elif (
                    latest["outcome"] in {"matched", "not_matched"}
                    and latest["invalidation_outcome"] not in {"failed", "unavailable"}
                    and latest["evidence_session_policy"] in {US_EXTENDED, US_RTH}
                    and evidence_is_current(
                        latest["evidence_at"], rule["timeframe"], datetime.now(timezone.utc),
                        outside_rth=latest["evidence_session_policy"] != US_RTH,
                    )
                ):
                    health = "healthy"
                else:
                    health = "unavailable"
            except (TypeError, ValueError):
                health = "unavailable"

        plan["account_id"] = plan.pop("owner_account_id")
        plan["rule"] = rule
        plan["latest_evaluation"] = latest
        plan["unreviewed_match_count"] = int(count)
        plan["review_evaluation"] = review
        plan["monitoring_health"] = health
        plan["monitoring_due_at"] = due_at
        return setup_timestamps(plan)

    async def list_setup_plans(self, owner_account_id: str, account_mode: str) -> list[dict]:
        def _do():
            assert self._conn is not None
            rows = self._conn.execute(
                """SELECT * FROM setup_plans
                   WHERE owner_account_id=? AND account_mode=?
                   ORDER BY updated_at DESC, id DESC""",
                (owner_account_id, account_mode),
            ).fetchall()
            return [self._setup_plan_summary(row) for row in rows]
        return await self._run_read(_do)

    async def get_setup_plan(
        self, plan_id: int, owner_account_id: str, account_mode: str
    ) -> dict | None:
        import json as _json

        def _do():
            assert self._conn is not None
            row = self._conn.execute(
                """SELECT * FROM setup_plans
                   WHERE id=? AND owner_account_id=? AND account_mode=?""",
                (plan_id, owner_account_id, account_mode),
            ).fetchone()
            if row is None:
                return None
            plan = self._setup_plan_summary(row)
            evaluations = self._conn.execute(
                "SELECT * FROM rule_evaluations WHERE plan_id=? ORDER BY id DESC LIMIT 200",
                (plan_id,),
            ).fetchall()
            plan["evaluations"] = [
                setup_timestamps({**dict(e), "condition_values": _json.loads(e["condition_values"])})
                for e in evaluations
            ]
            rule = plan["rule"]
            outstanding = self._conn.execute(
                """SELECT * FROM rule_evaluations
                   WHERE plan_id=? AND rule_id=? AND plan_revision=? AND rule_revision=?
                     AND (outcome='matched' OR invalidation_outcome='matched')
                     AND reviewed_at IS NULL
                   ORDER BY id DESC""",
                (plan_id, rule["id"], plan["revision"], rule["revision"]),
            ).fetchall() if rule is not None else []
            plan["unreviewed_matches"] = [
                setup_timestamps({**dict(e), "condition_values": _json.loads(e["condition_values"])})
                for e in outstanding
            ]
            hits = self._conn.execute(
                """SELECT h.*, r.name AS rule_name
                   FROM trigger_hits h JOIN trigger_rules r ON r.id=h.rule_id
                   WHERE r.setup_plan_id=? ORDER BY h.triggered_at DESC, h.id DESC LIMIT 200""",
                (plan_id,),
            ).fetchall()
            plan["hits"] = [
                {**dict(hit), "condition_values": _json.loads(hit["condition_values"])}
                for hit in hits
            ]
            return plan
        return await self._run_read(_do)

    async def create_setup_plan(
        self,
        *,
        owner_account_id: str,
        account_mode: str,
        conid: int,
        symbol: str,
        setup_type: str,
        waiting_intention: str,
        monitoring_mode: str,
        invalidation_reference: str | None,
        invalidation_condition: dict | None,
        timeframe: str | None,
        scan_interval_seconds: int | None,
        conditions: list[dict],
    ) -> int:
        import json as _json

        def _do():
            assert self._conn is not None
            with self._conn:
                if monitoring_mode == "automatic" and not conditions:
                    raise ValueError("automatic plans require at least one waiting condition")
                if monitoring_mode == "manual" and (conditions or invalidation_condition is not None):
                    raise ValueError("manual plans cannot have rule conditions")
                cur = self._conn.execute(
                    """INSERT INTO setup_plans
                       (owner_account_id, account_mode, conid, symbol, setup_type,
                        waiting_intention, monitoring_mode, invalidation_reference,
                        invalidation_condition_json)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (owner_account_id, account_mode, conid, symbol, setup_type,
                     waiting_intention, monitoring_mode, invalidation_reference,
                     _json.dumps(invalidation_condition) if invalidation_condition else None),
                )
                plan_id = int(cur.lastrowid)
                if monitoring_mode == "automatic":
                    if not timeframe or not scan_interval_seconds:
                        raise ValueError("automatic plans require a timeframe and scan interval")
                    rule_id = self._insert_setup_plan_rule(
                        plan_id=plan_id, owner_account_id=owner_account_id,
                        account_mode=account_mode, conid=conid, symbol=symbol,
                        setup_type=setup_type, timeframe=timeframe,
                        scan_interval_seconds=scan_interval_seconds,
                        conditions=conditions, invalidation_condition=invalidation_condition,
                    )
                    self._conn.execute(
                        "UPDATE setup_plans SET rule_id=? WHERE id=?", (rule_id, plan_id)
                    )
                return plan_id
        return await self._run_write(_do)

    async def update_setup_plan(
        self,
        plan_id: int,
        owner_account_id: str,
        account_mode: str,
        updates: dict,
    ) -> bool:
        import json as _json

        allowed = {
            "setup_type", "waiting_intention", "monitoring_mode",
            "invalidation_reference", "invalidation_condition", "timeframe",
            "scan_interval_seconds", "conditions",
        }
        if set(updates) - allowed:
            raise ValueError("unknown setup plan fields")

        def _do():
            assert self._conn is not None
            with self._conn:
                plan = self._conn.execute(
                    """SELECT * FROM setup_plans
                       WHERE id=? AND owner_account_id=? AND account_mode=?""",
                    (plan_id, owner_account_id, account_mode),
                ).fetchone()
                if plan is None:
                    return False
                if plan["lifecycle"] != "active":
                    raise ValueError("archived plans cannot be edited")
                if not updates:
                    raise ValueError("no fields to update")

                mode = updates.get("monitoring_mode", plan["monitoring_mode"])
                current_rule = None
                current_conditions: list[dict] = []
                current_invalidation = (
                    _json.loads(plan["invalidation_condition_json"])
                    if plan["invalidation_condition_json"] else None
                )
                if plan["rule_id"] is not None:
                    current_rule = self._conn.execute(
                        "SELECT * FROM trigger_rules WHERE id=? AND setup_plan_id=?",
                        (plan["rule_id"], plan_id),
                    ).fetchone()
                    if current_rule is None:
                        raise ValueError("linked rule is missing")
                    all_conditions = self._read_conditions(current_rule["id"])
                    current_conditions = [
                        {k: v for k, v in c.items() if k != "is_invalidation_condition"}
                        for c in all_conditions if not c["is_invalidation_condition"]
                    ]

                conditions = updates.get("conditions", current_conditions)
                invalidation = updates.get("invalidation_condition", current_invalidation)
                timeframe = updates.get("timeframe", current_rule["timeframe"] if current_rule else None)
                interval = updates.get(
                    "scan_interval_seconds",
                    current_rule["scan_interval_seconds"] if current_rule else None,
                )
                if mode == "automatic" and not conditions:
                    raise ValueError("automatic plans require at least one waiting condition")
                if mode == "automatic" and (not timeframe or not interval):
                    raise ValueError("automatic plans require a timeframe and scan interval")
                if mode == "manual" and (
                    updates.get("conditions") or updates.get("invalidation_condition")
                    or updates.get("timeframe") or updates.get("scan_interval_seconds")
                ):
                    raise ValueError("manual plans cannot have rule conditions")

                fields = {
                    key: updates[key]
                    for key in ("setup_type", "waiting_intention", "invalidation_reference")
                    if key in updates
                }
                fields["monitoring_mode"] = mode
                fields["invalidation_condition_json"] = (
                    _json.dumps(invalidation) if mode == "automatic" and invalidation else None
                )
                set_clause = ", ".join(f"{key}=?" for key in fields)
                self._conn.execute(
                    f"UPDATE setup_plans SET {set_clause}, revision=revision+1, "
                    "updated_at=datetime('now') WHERE id=?",
                    (*fields.values(), plan_id),
                )

                if mode == "manual" and current_rule is not None:
                    revision = int(current_rule["revision"]) + 1
                    self._conn.execute(
                        "UPDATE trigger_rules SET enabled=0, revision=?, updated_at=datetime('now') WHERE id=?",
                        (revision, current_rule["id"]),
                    )
                    self._save_rule_revision(current_rule["id"], revision)
                    self._conn.execute("UPDATE setup_plans SET rule_id=NULL WHERE id=?", (plan_id,))
                elif mode == "automatic" and current_rule is None:
                    rule_id = self._insert_setup_plan_rule(
                        plan_id=plan_id, owner_account_id=owner_account_id,
                        account_mode=account_mode, conid=plan["conid"], symbol=plan["symbol"],
                        setup_type=fields.get("setup_type", plan["setup_type"]),
                        timeframe=timeframe, scan_interval_seconds=interval,
                        conditions=conditions, invalidation_condition=invalidation,
                    )
                    self._conn.execute(
                        "UPDATE setup_plans SET rule_id=? WHERE id=?", (rule_id, plan_id)
                    )
                elif mode == "automatic" and current_rule is not None:
                    definition_changed = (
                        conditions != current_conditions
                        or invalidation != current_invalidation
                        or timeframe != current_rule["timeframe"]
                    )
                    if definition_changed:
                        revision = int(current_rule["revision"]) + 1
                        self._conn.execute(
                            """UPDATE trigger_rules SET name=?, timeframe=?, scan_interval_seconds=?,
                               revision=?, updated_at=datetime('now') WHERE id=?""",
                            (f"{plan['symbol']} {fields.get('setup_type', plan['setup_type'])}",
                             timeframe, interval, revision, current_rule["id"]),
                        )
                        self._replace_setup_rule_conditions(
                            current_rule["id"], conditions, invalidation
                        )
                        self._save_rule_revision(current_rule["id"], revision)
                    elif interval != current_rule["scan_interval_seconds"]:
                        self._conn.execute(
                            "UPDATE trigger_rules SET scan_interval_seconds=?, updated_at=datetime('now') WHERE id=?",
                            (interval, current_rule["id"]),
                        )
                return True
        return await self._run_write(_do)

    async def archive_setup_plan(
        self, plan_id: int, owner_account_id: str, account_mode: str
    ) -> bool:
        def _do():
            assert self._conn is not None
            with self._conn:
                plan = self._conn.execute(
                    """SELECT id, lifecycle FROM setup_plans
                       WHERE id=? AND owner_account_id=? AND account_mode=?""",
                    (plan_id, owner_account_id, account_mode),
                ).fetchone()
                if plan is None:
                    return False
                if plan["lifecycle"] == "archived":
                    return True
                rules = self._conn.execute(
                    "SELECT id, revision FROM trigger_rules WHERE setup_plan_id=? AND enabled=1",
                    (plan_id,),
                ).fetchall()
                for rule in rules:
                    revision = int(rule["revision"]) + 1
                    self._conn.execute(
                        "UPDATE trigger_rules SET enabled=0, revision=?, updated_at=datetime('now') WHERE id=?",
                        (revision, rule["id"]),
                    )
                    self._save_rule_revision(rule["id"], revision)
                self._conn.execute(
                    """UPDATE setup_plans SET lifecycle='archived', archived_at=datetime('now'),
                       revision=revision+1, updated_at=datetime('now') WHERE id=?""",
                    (plan_id,),
                )
                return True
        return await self._run_write(_do)

    async def get_active_setup_plan_rules(
        self, owner_account_id: str, account_mode: str
    ) -> list[dict]:
        def _do():
            assert self._conn is not None
            rows = self._conn.execute(
                """SELECT p.*, r.id AS current_rule_id, r.name AS rule_name,
                          r.revision AS rule_revision, r.enabled AS rule_enabled,
                          r.timeframe, r.scan_interval_seconds
                   FROM setup_plans p JOIN trigger_rules r ON r.id=p.rule_id
                   WHERE p.owner_account_id=? AND p.account_mode=?
                     AND p.lifecycle='active' AND p.monitoring_mode='automatic'
                     AND r.setup_plan_id=p.id AND r.enabled=1
                   ORDER BY p.id""",
                (owner_account_id, account_mode),
            ).fetchall()
            plans = []
            for row in rows:
                plan = dict(row)
                all_conditions = self._read_conditions(plan["current_rule_id"])
                plan["conditions"] = [
                    {k: v for k, v in c.items() if k != "is_invalidation_condition"}
                    for c in all_conditions if not c["is_invalidation_condition"]
                ]
                plan["invalidation_condition"] = next(
                    (
                        {k: v for k, v in c.items() if k != "is_invalidation_condition"}
                        for c in all_conditions if c["is_invalidation_condition"]
                    ),
                    None,
                )
                plan["rule"] = {
                    "id": plan["current_rule_id"],
                    "revision": plan["rule_revision"],
                    "name": plan["rule_name"],
                    "timeframe": plan["timeframe"],
                    "scan_interval_seconds": plan["scan_interval_seconds"],
                    "conditions": plan["conditions"],
                    "invalidation_condition": plan["invalidation_condition"],
                }
                plans.append(plan)
            return plans
        return await self._run_read(_do)

    async def record_setup_plan_evaluation(
        self,
        *,
        plan_id: int,
        owner_account_id: str,
        account_mode: str,
        plan_revision: int,
        rule_id: int,
        rule_revision: int,
        outcome: str,
        checked_at: str,
        evidence_at: str | None,
        condition_values: list[dict],
        failure_code: str | None = None,
        failure_message: str | None = None,
        invalidation_outcome: str | None = None,
        invalidation_failure_code: str | None = None,
        invalidation_failure_message: str | None = None,
        evidence_session_policy: str | None = None,
    ) -> dict | None:
        import json as _json

        if outcome not in {"matched", "not_matched", "failed", "unavailable"}:
            raise ValueError("invalid rule evaluation outcome")
        if invalidation_outcome not in {None, "matched", "not_matched", "failed", "unavailable"}:
            raise ValueError("invalid invalidation evaluation outcome")
        if invalidation_outcome is None and (
            invalidation_failure_code is not None or invalidation_failure_message is not None
        ):
            raise ValueError("invalidation failure details require an invalidation check")

        def _do():
            assert self._conn is not None
            with self._conn:
                current = self._conn.execute(
                    """SELECT p.conid, p.symbol, r.timeframe
                       FROM setup_plans p JOIN trigger_rules r ON r.id=p.rule_id
                       WHERE p.id=? AND p.owner_account_id=? AND p.account_mode=?
                         AND p.lifecycle='active' AND p.monitoring_mode='automatic'
                         AND p.revision=? AND p.rule_id=? AND r.revision=? AND r.enabled=1
                         AND r.setup_plan_id=p.id AND r.owner_account_id=p.owner_account_id
                         AND r.account_mode=p.account_mode AND r.conid=p.conid
                         AND r.watchlist_name IS NULL AND r.ibkr_mirror_target IS NULL""",
                    (plan_id, owner_account_id, account_mode, plan_revision,
                     rule_id, rule_revision),
                ).fetchone()
                if current is None:
                    return None
                cur = self._conn.execute(
                    """INSERT INTO rule_evaluations
                        (plan_id, plan_revision, rule_id, rule_revision, outcome, invalidation_outcome,
                        invalidation_failure_code, invalidation_failure_message,
                        checked_at, evidence_at, condition_values, failure_code, failure_message, evidence_session_policy)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (plan_id, plan_revision, rule_id, rule_revision, outcome, invalidation_outcome,
                     invalidation_failure_code, invalidation_failure_message,
                     checked_at, evidence_at, _json.dumps(condition_values),
                     failure_code, failure_message, evidence_session_policy),
                )
                evaluation_id = int(cur.lastrowid)
                hit_id = None
                matched_roles = []
                if outcome == "matched":
                    matched_roles.append("waiting")
                if invalidation_outcome == "matched":
                    matched_roles.append("invalidation")
                for role in matched_roles:
                    check_time = datetime.fromisoformat(checked_at)
                    if check_time.tzinfo is None:
                        check_time = check_time.replace(tzinfo=timezone.utc)
                    day = check_time.astimezone(_ET).strftime("%Y-%m-%d")
                    dedup_key = (
                        f"{rule_id}:r{rule_revision}:{current['conid']}:{day}:{current['timeframe']}"
                    )
                    if role == "invalidation":
                        dedup_key += ":invalidation"
                    role_values = [
                        value for value in condition_values
                        if value.get("condition_role") == role
                    ]
                    if (
                        role == "waiting" and not role_values
                        and all("condition_role" not in value for value in condition_values)
                    ):
                        role_values = condition_values
                    hit = self._conn.execute(
                        """INSERT OR IGNORE INTO trigger_hits
                           (rule_id, rule_revision, rule_evaluation_id, conid, symbol,
                            dedup_key, condition_values, watchlist_name)
                           VALUES (?, ?, ?, ?, ?, ?, ?, NULL)""",
                        (rule_id, rule_revision, evaluation_id, current["conid"],
                         current["symbol"], dedup_key, _json.dumps(role_values)),
                    )
                    if hit.rowcount:
                        if hit_id is None:
                            hit_id = int(hit.lastrowid)
                    else:
                        existing_hit = self._conn.execute(
                            "SELECT id FROM trigger_hits WHERE dedup_key=?", (dedup_key,)
                        ).fetchone()
                        if hit_id is None and existing_hit:
                            hit_id = int(existing_hit["id"])
                return {"evaluation_id": evaluation_id, "hit_id": hit_id}
        return await self._run_write(_do)

    async def review_setup_plan_events(
        self,
        plan_id: int,
        owner_account_id: str,
        account_mode: str,
        evaluation_ids: list[int],
    ) -> bool:
        ids = list(dict.fromkeys(evaluation_ids))
        if not ids:
            raise ValueError("at least one evaluation id is required")
        def _do():
            assert self._conn is not None
            with self._conn:
                plan = self._conn.execute(
                    """SELECT lifecycle, revision, rule_id FROM setup_plans
                       WHERE id=? AND owner_account_id=? AND account_mode=?""",
                    (plan_id, owner_account_id, account_mode),
                ).fetchone()
                if plan is None:
                    return False
                if plan["lifecycle"] != "active" or plan["rule_id"] is None:
                    raise ValueError("only active current plan matches can be reviewed")
                rule = self._conn.execute(
                    "SELECT revision FROM trigger_rules WHERE id=? AND setup_plan_id=?",
                    (plan["rule_id"], plan_id),
                ).fetchone()
                if rule is None:
                    raise ValueError("the current plan rule is unavailable")
                placeholders = ",".join("?" for _ in ids)
                matching = self._conn.execute(
                    f"""SELECT COUNT(*) AS n FROM rule_evaluations
                        WHERE plan_id=? AND rule_id=? AND plan_revision=? AND rule_revision=?
                          AND (outcome='matched' OR invalidation_outcome='matched')
                          AND id IN ({placeholders})""",
                    (plan_id, plan["rule_id"], plan["revision"], rule["revision"], *ids),
                ).fetchone()["n"]
                if matching != len(ids):
                    raise ValueError(
                        "evaluation ids must contain current waiting or invalidation matches for this plan"
                    )
                self._conn.execute(
                    f"""UPDATE rule_evaluations SET reviewed_at=COALESCE(reviewed_at, ?)
                        WHERE plan_id=? AND rule_id=? AND plan_revision=? AND rule_revision=?
                          AND (outcome='matched' OR invalidation_outcome='matched')
                          AND id IN ({placeholders})""",
                    (datetime.now(timezone.utc).isoformat(), plan_id, plan["rule_id"], plan["revision"], rule["revision"], *ids),
                )
                return True
        return await self._run_write(_do)
