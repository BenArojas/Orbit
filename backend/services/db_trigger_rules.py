"""SQLite trigger rules persistence."""
from datetime import datetime

class DbTriggerRules:
    async def get_trigger_rules(self, enabled_only: bool = False) -> list[dict]:
        def _do():
            assert self._conn is not None
            q = "SELECT * FROM trigger_rules WHERE setup_plan_id IS NULL"
            if enabled_only:
                q += " AND enabled=1"
            q += " ORDER BY id DESC"
            cur = self._conn.execute(q)
            cols = [d[0] for d in cur.description]
            rules = [dict(zip(cols, row)) for row in cur.fetchall()]
            for r in rules:
                r["conditions"] = self._read_conditions(r["id"])
            return rules
        return await self._run_read(_do)

    async def get_trigger_rule(self, rule_id: int) -> dict | None:
        def _do():
            assert self._conn is not None
            cur = self._conn.execute("SELECT * FROM trigger_rules WHERE id=?", (rule_id,))
            cols = [d[0] for d in cur.description]
            row = cur.fetchone()
            if not row:
                return None
            rule = dict(zip(cols, row))
            rule["conditions"] = self._read_conditions(rule_id)
            return rule
        return await self._run_read(_do)

    def _read_conditions(self, rule_id: int) -> list[dict]:
        """Synchronous helper — caller must hold the read or write lock."""
        assert self._conn is not None
        cur = self._conn.execute(
            "SELECT indicator, condition, threshold, news_candle_method, "
            "is_invalidation_condition "
            "FROM trigger_conditions WHERE rule_id=? ORDER BY order_index",
            (rule_id,),
        )
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]

    async def get_trigger_rules_for_watchlist(self, watchlist_name: str) -> list[dict]:
        def _do():
            assert self._conn is not None
            cur = self._conn.execute(
                "SELECT * FROM trigger_rules WHERE watchlist_name=? AND enabled=1 "
                "AND setup_plan_id IS NULL",
                (watchlist_name,),
            )
            cols = [d[0] for d in cur.description]
            rules = [dict(zip(cols, row)) for row in cur.fetchall()]
            for r in rules:
                r["conditions"] = self._read_conditions(r["id"])
            return rules
        return await self._run_read(_do)

    async def create_trigger_rule(
        self,
        *,
        name: str,
        watchlist_name: str | None,
        conid: int | None,
        symbol: str | None,
        template_id: int | None,
        ibkr_mirror_target: str | None,
        timeframe: str,
        scan_interval_seconds: int,
        enabled: bool,
        conditions: list[dict],
    ) -> int:
        def _do():
            assert self._conn is not None
            with self._conn:
                cur = self._conn.execute(
                    """INSERT INTO trigger_rules
                       (name, watchlist_name, conid, symbol, template_id,
                        ibkr_mirror_target, timeframe, scan_interval_seconds, enabled)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (name, watchlist_name, conid, symbol, template_id,
                     ibkr_mirror_target, timeframe, scan_interval_seconds, int(enabled)),
                )
                rule_id = cur.lastrowid
                for idx, c in enumerate(conditions):
                    self._conn.execute(
                        """INSERT INTO trigger_conditions
                           (rule_id, order_index, indicator, condition, threshold, news_candle_method)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        (rule_id, idx, c["indicator"], c["condition"],
                         c.get("threshold"), c.get("news_candle_method")),
                    )
                self._save_rule_revision(rule_id, 1)
                return rule_id
        return await self._run_write(_do)

    async def update_trigger_rule(self, rule_id: int, **fields) -> bool:
        """Partial update. If `conditions` is provided, replace all conditions atomically."""
        ALLOWED = {
            "name", "enabled", "timeframe", "scan_interval_seconds",
            "watchlist_name", "conid", "symbol", "template_id",
            "ibkr_mirror_target",
        }
        unknown = set(fields) - ALLOWED - {"conditions"}
        if unknown:
            raise ValueError(f"unknown update fields: {sorted(unknown)}")
        conditions = fields.pop("conditions", None)
        if not fields and conditions is None:
            return False
        def _do():
            assert self._conn is not None
            with self._conn:
                existing = self._conn.execute(
                    "SELECT setup_plan_id, revision FROM trigger_rules WHERE id=?",
                    (rule_id,),
                ).fetchone()
                if existing is None:
                    return False
                if existing["setup_plan_id"] is not None:
                    raise PermissionError("plan-linked rules must be edited through their setup plan")
                old_revision = int(existing["revision"])
                revision = old_revision + int(
                    bool(set(fields) & {"timeframe", "conid", "watchlist_name"})
                    or conditions is not None
                )
                if fields:
                    set_clause = ", ".join(f"{k}=?" for k in fields)
                    self._conn.execute(
                        f"UPDATE trigger_rules SET {set_clause}, revision=?, "
                        "updated_at=datetime('now') WHERE id=?",
                        (*fields.values(), revision, rule_id),
                    )
                else:
                    self._conn.execute(
                        "UPDATE trigger_rules SET revision=?, updated_at=datetime('now') WHERE id=?",
                        (revision, rule_id),
                    )
                if conditions is not None:
                    if not conditions:
                        raise ValueError("rule must have at least one condition")
                    self._conn.execute("DELETE FROM trigger_conditions WHERE rule_id=?", (rule_id,))
                    for idx, c in enumerate(conditions):
                        self._conn.execute(
                            """INSERT INTO trigger_conditions
                               (rule_id, order_index, indicator, condition, threshold, news_candle_method)
                               VALUES (?, ?, ?, ?, ?, ?)""",
                            (rule_id, idx, c["indicator"], c["condition"],
                             c.get("threshold"), c.get("news_candle_method")),
                        )
                self._save_rule_revision(rule_id, revision)
                return True
        updated = await self._run_write(_do)
        if updated and (
            conditions is not None
            or set(fields) & {"enabled", "ibkr_mirror_target", "timeframe", "conid", "watchlist_name"}
        ):
            self._invalidate_trigger_match_cache(int(rule_id))
        return updated

    async def delete_trigger_rule(self, rule_id: int) -> bool:
        def _do():
            assert self._conn is not None
            with self._conn:
                existing = self._conn.execute(
                    "SELECT setup_plan_id FROM trigger_rules WHERE id=?", (rule_id,)
                ).fetchone()
                if existing is None:
                    return False
                if existing["setup_plan_id"] is not None:
                    raise PermissionError("plan-linked rules cannot be deleted")
                cur = self._conn.execute("DELETE FROM trigger_rules WHERE id=?", (rule_id,))
                return cur.rowcount > 0
        deleted = await self._run_write(_do)
        if deleted:
            self._invalidate_trigger_match_cache(int(rule_id))
        return deleted

    def _save_rule_revision(self, rule_id: int, revision: int) -> None:
        """Persist the complete rule definition while the DB lock is held."""
        import json as _json

        rule = self._fetchone("SELECT * FROM trigger_rules WHERE id=?", (rule_id,))
        if rule is None:
            raise ValueError(f"rule {rule_id} not found")
        rule["conditions"] = self._read_conditions(rule_id)
        self._conn.execute(
            "INSERT OR REPLACE INTO trigger_rule_revisions "
            "(rule_id, revision, definition_json) VALUES (?, ?, ?)",
            (rule_id, revision, _json.dumps(rule, sort_keys=True)),
        )

    async def list_rule_templates(self) -> list[dict]:
        import json as _json
        def _do():
            assert self._conn is not None
            cur = self._conn.execute(
                "SELECT * FROM rule_templates ORDER BY is_builtin DESC, category, name"
            )
            cols = [d[0] for d in cur.description]
            rows = [dict(zip(cols, row)) for row in cur.fetchall()]
            for r in rows:
                r["conditions"] = _json.loads(r["conditions_json"])
                r["is_builtin"] = bool(r["is_builtin"])
                del r["conditions_json"]
            return rows
        return await self._run_read(_do)

    async def create_rule_template(
        self, *, name: str, description: str | None, category: str,
        default_timeframe: str, conditions: list[dict],
    ) -> int:
        import json as _json
        def _do():
            assert self._conn is not None
            with self._conn:
                cur = self._conn.execute(
                    """INSERT INTO rule_templates
                       (name, description, category, is_builtin, default_timeframe, conditions_json)
                       VALUES (?, ?, ?, 0, ?, ?)""",
                    (name, description, category, default_timeframe, _json.dumps(conditions)),
                )
                return cur.lastrowid
        return await self._run_write(_do)

    async def delete_rule_template(self, template_id: int) -> bool:
        """Builtins (is_builtin=1) are protected — deletion no-ops."""
        def _do():
            assert self._conn is not None
            with self._conn:
                cur = self._conn.execute(
                    "DELETE FROM rule_templates WHERE id=? AND is_builtin=0",
                    (template_id,),
                )
                return cur.rowcount > 0
        return await self._run_write(_do)
