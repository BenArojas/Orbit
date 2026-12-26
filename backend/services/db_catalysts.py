"""SQLite persistence mixin for catalyst calendar cache and custom playbook presets."""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timezone
from typing import Any
from uuid import uuid4


async def cached_earnings_within_days(
    db: Any, conid: int, today: date, max_days: int = 5,
) -> tuple[dict[str, Any], int] | None:
    """Return `(catalyst, days_until_earnings)` when cached earnings fall within `0..max_days`."""
    if db is None or conid <= 0 or not hasattr(db, "get_cached_catalyst"):
        return None
    cat = await db.get_cached_catalyst(conid)
    if not cat or not cat.get("earnings_date") or cat.get("earnings_status") == "unavailable":
        return None
    try:
        days = (date.fromisoformat(str(cat["earnings_date"])[:10]) - today).days
    except ValueError:
        return None
    return (cat, days) if 0 <= days <= max_days else None


class DbCatalysts:
    """Persistent catalyst cache and custom playbook parameter presets mixed into DatabaseService."""

    async def get_cached_catalyst(self, conid: int) -> dict[str, Any] | None:
        def _read() -> dict[str, Any] | None:
            row = self._fetchone(
                """SELECT conid, symbol, earnings_date, ex_dividend_date,
                          earnings_status, dividend_status, source, fetched_date, payload_json
                   FROM catalyst_calendar_cache WHERE conid = ?""",
                (int(conid),),
            )
            if not row:
                return None
            payload = json.loads(row["payload_json"])
            return {**row, "payload": payload}

        return await self._run_read(_read)

    async def upsert_cached_catalyst(
        self, *, conid: int, symbol: str, earnings_date: str | None, ex_dividend_date: str | None,
        earnings_status: str, dividend_status: str, source: str, fetched_date: str, payload: dict[str, Any],
    ) -> None:
        params = (
            int(conid), symbol.upper(), earnings_date, ex_dividend_date,
            earnings_status, dividend_status, source, fetched_date, json.dumps(payload),
        )

        def _write() -> None:
            assert self._conn is not None
            with self._conn:
                self._conn.execute(
                    """INSERT INTO catalyst_calendar_cache
                       (conid, symbol, earnings_date, ex_dividend_date, earnings_status,
                        dividend_status, source, fetched_date, payload_json)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(conid) DO UPDATE SET
                         symbol=excluded.symbol, earnings_date=excluded.earnings_date,
                         ex_dividend_date=excluded.ex_dividend_date, earnings_status=excluded.earnings_status,
                         dividend_status=excluded.dividend_status, source=excluded.source,
                         fetched_date=excluded.fetched_date, payload_json=excluded.payload_json""",
                    params,
                )

        await self._run_write(_write)

    async def list_playbook_presets(self) -> list[dict[str, Any]]:
        def _read() -> list[dict[str, Any]]:
            rows = self._fetchall(
                """SELECT id, name, description, settings_json, created_at, updated_at
                   FROM playbook_presets ORDER BY updated_at DESC, name ASC"""
            )
            return [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "description": r["description"],
                    "settings": json.loads(r["settings_json"]),
                    "created_at": r["created_at"],
                    "updated_at": r["updated_at"],
                }
                for r in rows
            ]

        return await self._run_read(_read)

    async def get_playbook_preset(self, preset_id: str) -> dict[str, Any] | None:
        def _read() -> dict[str, Any] | None:
            r = self._fetchone(
                """SELECT id, name, description, settings_json, created_at, updated_at
                   FROM playbook_presets WHERE id = ?""",
                (preset_id,),
            )
            if not r:
                return None
            return {
                "id": r["id"],
                "name": r["name"],
                "description": r["description"],
                "settings": json.loads(r["settings_json"]),
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }

        return await self._run_read(_read)

    async def create_playbook_preset(
        self,
        *,
        name: str,
        description: str,
        settings: dict[str, Any],
    ) -> dict[str, Any]:
        preset_id = f"pb_{uuid4().hex[:12]}"
        now = datetime.now(timezone.utc).isoformat()

        def _write() -> dict[str, Any]:
            assert self._conn is not None
            try:
                with self._conn:
                    self._conn.execute(
                        """INSERT INTO playbook_presets
                           (id, name, description, settings_json, created_at, updated_at)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        (preset_id, name.strip(), description.strip(), json.dumps(settings), now, now),
                    )
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"A playbook preset named '{name.strip()}' already exists.") from exc
            return {
                "id": preset_id,
                "name": name.strip(),
                "description": description.strip(),
                "settings": settings,
                "created_at": now,
                "updated_at": now,
            }

        return await self._run_write(_write)

    async def update_playbook_preset(
        self, preset_id: str, *, name: str | None = None, description: str | None = None, settings: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        now = datetime.now(timezone.utc).isoformat()

        def _write() -> dict[str, Any] | None:
            assert self._conn is not None
            existing = self._fetchone(
                "SELECT id, name, description, settings_json, created_at FROM playbook_presets WHERE id = ?", (preset_id,),
            )
            if not existing:
                return None
            new_name = name.strip() if name is not None else existing["name"]
            new_desc = description.strip() if description is not None else existing["description"]
            new_settings = settings if settings is not None else json.loads(existing["settings_json"])
            try:
                with self._conn:
                    self._conn.execute(
                        "UPDATE playbook_presets SET name = ?, description = ?, settings_json = ?, updated_at = ? WHERE id = ?",
                        (new_name, new_desc, json.dumps(new_settings), now, preset_id),
                    )
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"A playbook preset named '{new_name}' already exists.") from exc
            return {
                "id": preset_id, "name": new_name, "description": new_desc,
                "settings": new_settings, "created_at": existing["created_at"], "updated_at": now,
            }

        return await self._run_write(_write)

    async def delete_playbook_preset(self, preset_id: str) -> bool:
        def _write() -> bool:
            assert self._conn is not None
            with self._conn:
                cur = self._conn.execute("DELETE FROM playbook_presets WHERE id = ?", (preset_id,))
                return cur.rowcount > 0

        return await self._run_write(_write)
