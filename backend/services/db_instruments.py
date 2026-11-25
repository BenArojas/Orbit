"""SQLite instruments persistence."""
from datetime import datetime, timezone

class DbInstruments:
    async def get_instrument(self, conid: int) -> dict | None:
        """
        Look up a cached instrument by conid.
        Returns None if we haven't resolved this conid yet.
        """
        return await self._run_read(lambda: self._fetchone(
            "SELECT * FROM instruments WHERE conid = ?",
            (conid,),
        ))

    async def get_instruments_by_conids(self, conids: list[int]) -> list[dict]:
        """
        Bulk lookup — get cached instruments for a list of conids.
        Only returns rows that exist in cache (doesn't hit IBKR).
        """
        if not conids:
            return []
        placeholders = ",".join("?" for _ in conids)
        return await self._run_read(lambda: self._fetchall(
            f"SELECT * FROM instruments WHERE conid IN ({placeholders})",
            tuple(conids),
        ))

    async def upsert_instrument(
        self,
        conid: int,
        symbol: str,
        company_name: str = "",
        sec_type: str = "STK",
    ) -> None:
        """
        Cache an instrument. If it already exists, refresh the timestamp.
        Called automatically by the market router when resolving conids.

        This is the ONLY write path — other Orbit modules don't call this.
        """
        def _upsert() -> None:
            self._execute(
                """INSERT INTO instruments (conid, symbol, company_name, sec_type, cached_at)
                   VALUES (?, ?, ?, ?, datetime('now'))
                   ON CONFLICT(conid) DO UPDATE SET
                       symbol = ?,
                       company_name = ?,
                       sec_type = ?,
                       cached_at = datetime('now')""",
                (conid, symbol, company_name, sec_type,
                 symbol, company_name, sec_type),
            )
            assert self._conn is not None
            self._conn.commit()

        await self._run_write(_upsert)

    async def search_instruments_local(self, query: str) -> list[dict]:
        """
        Search the local cache by symbol or company name.
        Useful for quick typeahead before hitting IBKR's slower search API.
        """
        pattern = f"%{query}%"
        return await self._run_read(lambda: self._fetchall(
            """SELECT * FROM instruments
               WHERE symbol LIKE ? OR company_name LIKE ?
               ORDER BY symbol LIMIT 20""",
            (pattern, pattern),
        ))

    # ── Conid Cache CRUD (Phase 8 / Task 1.5) ─────────────────
    # Lookup-direction cache: (symbol, sec_type) → conid. Conid mappings
    # are stable across IBKR sessions, so the TTL is effectively forever.
    # IBKRService.get_conid() reads here first; on miss, hits IBKR and
    # writes via upsert_cached_conid. force_refresh bypasses the read.

    async def get_cached_conid(
        self, symbol: str, sec_type: str = ""
    ) -> dict | None:
        """Look up a previously-resolved conid by (symbol, sec_type).

        Returns the row as a dict (`conid`, `asset_class`, `name`,
        `resolved_at`) or None on miss. Both lookup keys are uppercased
        on the way in so the cache is case-insensitive on symbol but
        preserves the exact stored sec_type hint string.
        """
        return await self._run_read(
            lambda: self._fetchone(
                "SELECT * FROM conid_cache WHERE symbol = ? AND sec_type = ?",
                (symbol.upper(), sec_type.upper()),
            )
        )

    async def upsert_cached_conid(
        self,
        symbol: str,
        sec_type: str,
        conid: int,
        asset_class: str = "",
        name: str = "",
    ) -> None:
        """Cache a resolved conid keyed by (symbol, sec_type).

        Idempotent: if the same (symbol, sec_type) is resolved again
        (e.g. force_refresh), the existing row is updated in place and
        `resolved_at` is bumped to now. Conids are stable across IBKR
        sessions, so under normal use the conid value never changes —
        only the timestamp does.
        Concurrency: serialised behind `self._write_lock` (via
        `_run_write`) so 11 parallel sectors get_conid() calls don't
        trip SQLITE_MISUSE on the shared connection. See `__init__`
        for the full rationale.
        """
        def _upsert() -> None:
            now = int(datetime.now(timezone.utc).timestamp())
            self._execute(
                """INSERT INTO conid_cache
                       (symbol, sec_type, conid, asset_class, name, resolved_at)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(symbol, sec_type) DO UPDATE SET
                       conid = excluded.conid,
                       asset_class = excluded.asset_class,
                       name = excluded.name,
                       resolved_at = excluded.resolved_at""",
                (symbol.upper(), sec_type.upper(), conid, asset_class, name, now),
            )
            assert self._conn is not None
            self._conn.commit()

        await self._run_write(_upsert)
