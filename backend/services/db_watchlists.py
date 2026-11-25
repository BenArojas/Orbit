"""SQLite watchlists persistence."""
import json
from datetime import datetime

class DbWatchlists:
    async def local_watchlists(self) -> list[dict]:
        return await self._run_read(
            lambda: self._fetchall("SELECT id, name FROM orbit_watchlists ORDER BY position, id")
        )

    async def local_watchlist_rows(self, watchlist_id: str) -> list[dict]:
        rows = await self._run_read(lambda: self._fetchall(
            "SELECT data_json FROM orbit_watchlist_rows WHERE watchlist_id=? ORDER BY position",
            (watchlist_id,),
        ))
        return [json.loads(row["data_json"]) for row in rows]

    async def create_local_watchlist(self, name: str) -> dict:
        from uuid import uuid4
        item = {"id": f"local:{uuid4().hex}", "name": name}
        def _create() -> None:
            assert self._conn is not None
            with self._conn:
                self._conn.execute(
                    "INSERT INTO orbit_watchlists VALUES (?, ?, "
                    "(SELECT COALESCE(MAX(position), -1)+1 FROM orbit_watchlists))",
                    (item["id"], name),
                )
        await self._run_write(_create)
        return item

    async def create_local_watchlist_with_rows(self, name: str, rows: list[dict]) -> dict:
        """Create one local watchlist with all rows atomically (D58)."""
        from uuid import uuid4
        item = {"id": f"local:{uuid4().hex}", "name": name}
        def _create() -> None:
            assert self._conn is not None
            with self._conn:
                position = self._conn.execute(
                    "SELECT COALESCE(MAX(position), -1)+1 FROM orbit_watchlists"
                ).fetchone()[0]
                self._conn.execute(
                    "INSERT INTO orbit_watchlists VALUES (?, ?, ?)",
                    (item["id"], name, position),
                )
                self._conn.executemany(
                    "INSERT INTO orbit_watchlist_rows VALUES (?, ?, ?)",
                    [(item["id"], i, json.dumps(row, allow_nan=False))
                     for i, row in enumerate(rows)],
                )
        await self._run_write(_create)
        return item

    async def delete_local_watchlist(self, watchlist_id: str) -> None:
        await self.execute("DELETE FROM orbit_watchlists WHERE id=?", (watchlist_id,))

    async def edit_local_watchlist(
        self, watchlist_id: str, conid: int, *, remove: bool = False
    ) -> bool:
        def _edit() -> bool:
            assert self._conn is not None
            with self._conn:
                if not self._fetchone("SELECT id FROM orbit_watchlists WHERE id=?", (watchlist_id,)):
                    raise ValueError("Watchlist not found")
                rows = self._fetchall(
                    "SELECT position, data_json FROM orbit_watchlist_rows WHERE watchlist_id=? ORDER BY position",
                    (watchlist_id,),
                )
                matches = [row for row in rows if int(
                    json.loads(row["data_json"]).get("conid")
                    or json.loads(row["data_json"]).get("C") or 0
                ) == conid]
                if remove:
                    self._conn.executemany(
                        "DELETE FROM orbit_watchlist_rows WHERE watchlist_id=? AND position=?",
                        [(watchlist_id, row["position"]) for row in matches],
                    )
                    return bool(matches)
                if matches:
                    return False
                instrument = self._fetchone("SELECT * FROM instruments WHERE conid=?", (conid,)) or {}
                row = {"conid": conid, "symbol": instrument.get("symbol", ""),
                       "name": instrument.get("company_name", "")}
                position = max((r["position"] for r in rows), default=-1) + 1
                self._conn.execute(
                    "INSERT INTO orbit_watchlist_rows VALUES (?, ?, ?)",
                    (watchlist_id, position, json.dumps(row)),
                )
                return True
        return await self._run_write(_edit)

    async def get_all_watchlist_configs(self) -> list[dict]:
        """Return every configured watchlist (name + override days)."""
        return await self._run_read(lambda: self._fetchall(
            "SELECT name, auto_expire_days, updated_at FROM watchlist_config ORDER BY name",
        ))

    async def get_watchlist_config(self, name: str) -> dict | None:
        """Look up a single watchlist's config row. None if not configured."""
        return await self._run_read(lambda: self._fetchone(
            "SELECT name, auto_expire_days, updated_at FROM watchlist_config WHERE name = ?",
            (name,),
        ))

    async def upsert_watchlist_config(
        self, name: str, auto_expire_days: int | None
    ) -> None:
        """
        Create or update the override for a target watchlist.

        auto_expire_days=None is meaningful here: it stores an explicit
        "no auto-expire for this watchlist" override that wins over the
        per-rule value. To remove the override entirely, call
        delete_watchlist_config().
        """
        def _upsert() -> None:
            self._execute(
                """INSERT INTO watchlist_config (name, auto_expire_days, updated_at)
                   VALUES (?, ?, datetime('now'))
                   ON CONFLICT(name) DO UPDATE SET
                       auto_expire_days = excluded.auto_expire_days,
                       updated_at = datetime('now')""",
                (name, auto_expire_days),
            )
            assert self._conn is not None
            self._conn.commit()

        await self._run_write(_upsert)

    async def delete_watchlist_config(self, name: str) -> bool:
        """
        Remove a watchlist's override. Rules that target this watchlist
        will fall back to their own auto_expire_days after this.
        """
        def _delete() -> bool:
            cursor = self._execute(
                "DELETE FROM watchlist_config WHERE name = ?", (name,)
            )
            assert self._conn is not None
            self._conn.commit()
            return cursor.rowcount > 0

        return await self._run_write(_delete)
