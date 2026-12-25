"""SQLite trigger hits persistence."""
import asyncio
import sqlite3
from datetime import datetime

_TriggerMatchKey = tuple[int, int, int]


class DbTriggerHits:
    def _ensure_cleared_cache(self) -> set[_TriggerMatchKey]:
        cache = getattr(self, "_cleared_trigger_matches", None)
        if cache is None:
            cache = set()
            self._cleared_trigger_matches = cache
        return cache

    def _in_flight_match_map(self) -> dict[_TriggerMatchKey, int]:
        inflight = getattr(self, "_in_flight_trigger_matches", None)
        if inflight is None:
            inflight = {}
            self._in_flight_trigger_matches = inflight
        return inflight

    def _invalidate_trigger_match_cache(self, rule_id: int | None = None) -> None:
        cache = getattr(self, "_cleared_trigger_matches", None)
        if rule_id is None:
            self._cleared_trigger_matches = None
            self._trigger_match_cache_hydrated = False
            return
        if cache is None:
            return
        cache.difference_update({k for k in cache if k[0] == rule_id})

    def _hydrate_cleared_matches_sync(self) -> set[_TriggerMatchKey]:
        assert self._conn is not None
        cur = self._conn.execute(
            "SELECT rule_id, rule_revision, conid FROM trigger_match_state WHERE matched=0"
        )
        return {(int(r[0]), int(r[1]), int(r[2])) for r in cur.fetchall()}

    def _clear_trigger_match_sync(
        self, rule_id: int, rule_revision: int, conid: int
    ) -> tuple[bool, bool]:
        """Clear a match row only if needed. Returns (did_write, is_cleared)."""
        assert self._conn is not None
        row = self._conn.execute(
            "SELECT matched FROM trigger_match_state WHERE rule_id=? AND rule_revision=? AND conid=?",
            (rule_id, rule_revision, conid),
        ).fetchone()
        if row is not None and int(row[0]) == 0:
            return False, True
        with self._conn:
            cur = self._conn.execute(
                "INSERT INTO trigger_match_state (rule_id, rule_revision, conid, matched, episode) "
                "SELECT id, revision, ?, 0, 0 FROM trigger_rules WHERE id=? AND revision=? AND enabled=1 "
                "AND setup_plan_id IS NULL AND ibkr_mirror_target IS NULL "
                "ON CONFLICT(rule_id, rule_revision, conid) DO UPDATE SET matched=0",
                (conid, rule_id, rule_revision),
            )
        wrote = cur.rowcount > 0
        return wrote, wrote

    async def record_trigger_hit(
        self,
        *,
        rule_id: int,
        conid: int,
        symbol: str,
        dedup_key: str,
        condition_values: list[dict],
        watchlist_name: str | None,
        rule_revision: int | None = None,
        rule_evaluation_id: int | None = None,
        source_watchlist: str | None = None,
        target_watchlist: str | None = None,
        expires_at: str | None = None,
        repeat_on_transition: bool = False,
    ) -> int | None:
        """Insert a hit. Returns hit id, or None if dedup_key already existed."""
        import json as _json
        def _do():
            assert self._conn is not None
            with self._conn:
                hit_key = dedup_key
                episode = 0
                if repeat_on_transition:
                    rule = self._conn.execute(
                        "SELECT id FROM trigger_rules WHERE id=? AND revision=? AND enabled=1 "
                        "AND setup_plan_id IS NULL AND ibkr_mirror_target IS NULL",
                        (rule_id, rule_revision),
                    ).fetchone()
                    if not rule:
                        return None
                    state = self._conn.execute(
                        "SELECT matched, episode FROM trigger_match_state WHERE rule_id=? AND rule_revision=? AND conid=?",
                        (rule_id, rule_revision, conid),
                    ).fetchone()
                    if state is None:
                        # Existing alerts stay quiet until a complete check observes the condition clear.
                        prior = self._conn.execute(
                            "SELECT 1 FROM trigger_hits WHERE rule_id=? AND conid=? AND COALESCE(rule_revision, 1)=? LIMIT 1",
                            (rule_id, conid, rule_revision),
                        ).fetchone()
                        self._conn.execute(
                            "INSERT INTO trigger_match_state (rule_id, rule_revision, conid, matched, episode) VALUES (?, ?, ?, ?, 0)",
                            (rule_id, rule_revision, conid, int(prior is not None)),
                        )
                        if prior:
                            return None
                    elif state["matched"]:
                        return None
                    episode = (state["episode"] if state else 0) + 1
                    hit_key = f"{rule_id}:r{rule_revision}:{conid}:episode:{episode}"
                try:
                    cur = self._conn.execute(
                        """INSERT INTO trigger_hits
                           (rule_id, rule_revision, rule_evaluation_id, conid, symbol,
                            dedup_key, condition_values,
                            watchlist_name, source_watchlist, target_watchlist, expires_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (rule_id, rule_revision, rule_evaluation_id, conid, symbol,
                         hit_key, _json.dumps(condition_values),
                         watchlist_name, source_watchlist, target_watchlist, expires_at),
                    )
                    if repeat_on_transition:
                        self._conn.execute(
                            "UPDATE trigger_match_state SET matched=1, episode=? WHERE rule_id=? AND rule_revision=? AND conid=?",
                            (episode, rule_id, rule_revision, conid),
                        )
                    return cur.lastrowid
                except sqlite3.IntegrityError:
                    # UNIQUE(dedup_key) — already fired today for this rule+conid+interval
                    return None
        match_key: _TriggerMatchKey | None = None
        if repeat_on_transition:
            if rule_revision is not None:
                match_key = (int(rule_id), int(rule_revision), int(conid))
                inflight = self._in_flight_match_map()
                inflight[match_key] = inflight.get(match_key, 0) + 1
                self._ensure_cleared_cache().discard(match_key)
            else:
                self._invalidate_trigger_match_cache(int(rule_id))
        try:
            return await self._run_write(_do)
        finally:
            if match_key is not None:
                inflight = self._in_flight_match_map()
                remaining = inflight.get(match_key, 0) - 1
                if remaining <= 0:
                    inflight.pop(match_key, None)
                else:
                    inflight[match_key] = remaining
                self._ensure_cleared_cache().discard(match_key)

    async def clear_trigger_match(self, rule_id: int, rule_revision: int, conid: int) -> None:
        key: _TriggerMatchKey = (int(rule_id), int(rule_revision), int(conid))
        inflight = self._in_flight_match_map()
        cache = self._ensure_cleared_cache()
        if getattr(self, "_trigger_match_cache_hydrated", False) and key in cache and key not in inflight:
            return

        async with self._write_lock:
            cache = await self._ensure_cleared_hydrated_locked(inflight)
            if key in cache and key not in inflight:
                return
            did_write, is_cleared = await asyncio.to_thread(
                self._clear_trigger_match_sync, key[0], key[1], key[2],
            )
            if did_write:
                self._write_seq += 1
            if is_cleared and key not in inflight:
                cache.add(key)

    async def _ensure_cleared_hydrated_locked(
        self, inflight: dict[_TriggerMatchKey, int]
    ) -> set[_TriggerMatchKey]:
        cache = self._ensure_cleared_cache()
        if getattr(self, "_trigger_match_cache_hydrated", False):
            return cache
        rows = await asyncio.to_thread(self._hydrate_cleared_matches_sync)
        cache.update(rows)
        for pending_key in inflight:
            cache.discard(pending_key)
        self._trigger_match_cache_hydrated = True
        return cache

    async def get_trigger_hits(
        self,
        limit: int = 200,
        status: str = "active",
        watchlist: str | None = None,
    ) -> list[dict]:
        """status: active | dismissed | snoozed | all."""
        import json as _json
        def _do():
            assert self._conn is not None
            clauses: list[str] = []
            params: list = []
            if status == "active":
                clauses.append("dismissed_at IS NULL")
                clauses.append("(snoozed_until IS NULL OR snoozed_until < datetime('now'))")
            elif status == "dismissed":
                clauses.append("dismissed_at IS NOT NULL")
            elif status == "snoozed":
                clauses.append("snoozed_until IS NOT NULL AND snoozed_until >= datetime('now')")
            # status == "all": no clauses
            if watchlist:
                clauses.append("h.watchlist_name=?")
                params.append(watchlist)
            clauses.append("r.setup_plan_id IS NULL")
            where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
            q = f"""
                SELECT h.*, r.name AS rule_name
                FROM trigger_hits h
                LEFT JOIN trigger_rules r ON r.id = h.rule_id
                {where}
                ORDER BY h.triggered_at DESC, h.id DESC
                LIMIT ?
            """
            cur = self._conn.execute(q, (*params, limit))
            cols = [d[0] for d in cur.description]
            rows = [dict(zip(cols, row)) for row in cur.fetchall()]
            for r in rows:
                r["condition_values"] = _json.loads(r["condition_values"])
            return rows
        return await self._run_read(_do)

    async def dismiss_trigger_hit(self, hit_id: int) -> bool:
        def _do():
            assert self._conn is not None
            with self._conn:
                cur = self._conn.execute(
                    "UPDATE trigger_hits SET dismissed_at=datetime('now') WHERE id<=? "
                    "AND rule_id=(SELECT rule_id FROM trigger_hits WHERE id=?) "
                    "AND conid=(SELECT conid FROM trigger_hits WHERE id=?) "
                    "AND rule_id IN (SELECT id FROM trigger_rules WHERE setup_plan_id IS NULL)",
                    (hit_id, hit_id, hit_id),
                )
                return cur.rowcount > 0
        return await self._run_write(_do)

    async def snooze_trigger_hit(self, hit_id: int, minutes: int) -> bool:
        def _do():
            assert self._conn is not None
            with self._conn:
                cur = self._conn.execute(
                    "UPDATE trigger_hits "
                    "SET snoozed_until=datetime('now', ? || ' minutes') WHERE id=? "
                    "AND rule_id IN (SELECT id FROM trigger_rules WHERE setup_plan_id IS NULL)",
                    (f"+{minutes}", hit_id),
                )
                return cur.rowcount > 0
        return await self._run_write(_do)

    async def get_expired_hits(self) -> list[dict]:
        """
        Return trigger_hits with expires_at in the past that haven't been
        moved back yet. Used by the scanner's IBKR-mirror return pass to
        auto-revert symbols out of their target watchlist when their
        auto-expire window elapses.

        Only hits that opted into IBKR mirror (rule has ibkr_mirror_target
        set, populated source/target_watchlist on the hit) reach this path —
        tag-only hits leave expires_at NULL and never appear here.
        """
        import json as _json

        def _do():
            assert self._conn is not None
            cur = self._conn.execute(
                """
                SELECT h.*, r.name AS rule_name, r.ibkr_mirror_target
                FROM trigger_hits h
                LEFT JOIN trigger_rules r ON r.id = h.rule_id
                WHERE h.expires_at IS NOT NULL
                  AND h.expires_at <= datetime('now')
                  AND h.moved_back = 0
                ORDER BY h.expires_at ASC
                """,
            )
            cols = [d[0] for d in cur.description]
            rows = [dict(zip(cols, row)) for row in cur.fetchall()]
            for r in rows:
                r["condition_values"] = _json.loads(r["condition_values"])
            return rows

        return await self._run_read(_do)

    async def mark_moved_back(self, hit_id: int) -> bool:
        """Flip moved_back=1 on a hit once the IBKR return-move completes."""
        def _do():
            assert self._conn is not None
            with self._conn:
                cur = self._conn.execute(
                    "UPDATE trigger_hits SET moved_back = 1 WHERE id = ?",
                    (hit_id,),
                )
                return cur.rowcount > 0

        return await self._run_write(_do)

    async def get_active_tags(self, conids: list[int]) -> dict[int, list[dict]]:
        """Return {conid: [{rule_id, rule_name, indicators[], fired_at}]} for active hits."""
        import json as _json
        if not conids:
            return {}
        def _do():
            assert self._conn is not None
            placeholders = ",".join("?" * len(conids))
            cur = self._conn.execute(
                f"""SELECT h.conid, h.rule_id, r.name AS rule_name,
                           h.condition_values, h.triggered_at
                    FROM trigger_hits h
                    LEFT JOIN trigger_rules r ON r.id = h.rule_id
                    WHERE h.conid IN ({placeholders})
                      AND r.setup_plan_id IS NULL
                      AND h.dismissed_at IS NULL
                      AND (h.snoozed_until IS NULL OR h.snoozed_until < datetime('now'))
                    ORDER BY h.triggered_at DESC""",
                tuple(conids),
            )
            cols = [d[0] for d in cur.description]
            out: dict[int, list[dict]] = {c: [] for c in conids}
            for row in cur.fetchall():
                r = dict(zip(cols, row))
                indicators = [v["indicator"] for v in _json.loads(r["condition_values"])]
                out[r["conid"]].append({
                    "rule_id": r["rule_id"],
                    "rule_name": r["rule_name"],
                    "indicators": indicators,
                    "fired_at": r["triggered_at"],
                })
            return out
        return await self._run_read(_do)
