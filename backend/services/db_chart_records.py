"""SQLite chart records persistence."""
import sqlite3
from datetime import datetime

class DbChartRecords:
    async def save_locked_fib(
        self,
        conid: int,
        timeframe: str,
        tool_type: str,
        swing_high_price: float,
        swing_high_time: int,
        swing_low_price: float,
        swing_low_time: int,
        direction: str,
        user_note: str | None = None,
    ) -> int:
        """
        Lock a fib drawing. Returns the new row ID.

        If the exact same swing (conid + timeframe + tool_type + timestamps)
        is already locked, the INSERT is rejected by the UNIQUE constraint
        and we return the existing row's ID.
        """
        def _insert() -> int:
            try:
                cursor = self._execute(
                    """INSERT INTO locked_fibonacci_drawings
                       (conid, timeframe, tool_type, swing_high_price, swing_high_time,
                        swing_low_price, swing_low_time, direction, user_note)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (conid, timeframe, tool_type, swing_high_price, swing_high_time,
                     swing_low_price, swing_low_time, direction, user_note),
                )
                assert self._conn is not None
                self._conn.commit()
                assert cursor.lastrowid is not None
                return cursor.lastrowid
            except sqlite3.IntegrityError:
                # Already locked — find and return the existing row
                row = self._fetchone(
                    """SELECT id FROM locked_fibonacci_drawings
                       WHERE conid=? AND timeframe=? AND tool_type=?
                         AND swing_high_time=? AND swing_low_time=?""",
                    (conid, timeframe, tool_type, swing_high_time, swing_low_time),
                )
                return row["id"] if row else -1

        return await self._run_write(_insert)

    async def delete_locked_fib(self, lock_id: int) -> bool:
        """Unlock (delete) a locked fib by its row ID."""
        def _delete() -> bool:
            cursor = self._execute(
                "DELETE FROM locked_fibonacci_drawings WHERE id = ?", (lock_id,)
            )
            assert self._conn is not None
            self._conn.commit()
            return cursor.rowcount > 0

        return await self._run_write(_delete)

    async def delete_locked_fibs_for_conid(self, conid: int) -> int:
        """Delete every locked fib for an instrument. Returns the count removed."""
        def _delete() -> int:
            cursor = self._execute(
                "DELETE FROM locked_fibonacci_drawings WHERE conid = ?", (conid,)
            )
            assert self._conn is not None
            self._conn.commit()
            return cursor.rowcount

        return await self._run_write(_delete)

    async def list_locked_fibs(self, conid: int) -> list[dict]:
        """
        Get all locked fib drawings for a given instrument (by conid).

        Locked fibs show on ALL timeframes, so the frontend fetches them
        once per instrument — not per timeframe.
        """
        return await self._run_read(lambda: self._fetchall(
            """SELECT * FROM locked_fibonacci_drawings
               WHERE conid = ?
               ORDER BY locked_at DESC""",
            (conid,),
        ))

    async def get_locked_fib(self, lock_id: int) -> dict | None:
        """Get a single locked fib by ID."""
        return await self._run_read(lambda: self._fetchone(
            "SELECT * FROM locked_fibonacci_drawings WHERE id = ?",
            (lock_id,),
        ))

    # ── Chart Drawing Operations (drawing-tools-plan.md Branch 1) ────

    async def save_drawing(
        self,
        conid: int,
        kind: str,
        anchors_json: str,
        style_json: str | None = None,
    ) -> int:
        """
        Insert a new drawing and return its auto-assigned id.

        anchors_json / style_json must already be serialised to JSON strings
        by the router before calling this method.
        """
        import json as _json  # local import — avoid top-level shadowing

        def _insert() -> int:
            assert self._conn is not None
            cursor = self._conn.execute(
                """INSERT INTO chart_drawings (conid, kind, anchors_json, style_json)
                   VALUES (?, ?, ?, ?)""",
                (conid, kind, anchors_json, style_json),
            )
            self._conn.commit()
            assert cursor.lastrowid is not None
            return cursor.lastrowid

        return await self._run_write(_insert)

    async def update_drawing(
        self,
        drawing_id: int,
        anchors_json: str | None = None,
        style_json: str | None = None,
    ) -> bool:
        """
        Partial update — only the fields supplied are written.
        Returns True if a row was updated, False if the id was not found.
        """
        from datetime import datetime as _dt

        def _update() -> bool:
            assert self._conn is not None
            fields: list[str] = ["updated_at = ?"]
            params: list[object] = [_dt.utcnow().strftime("%Y-%m-%d %H:%M:%S")]

            if anchors_json is not None:
                fields.append("anchors_json = ?")
                params.append(anchors_json)
            if style_json is not None:
                fields.append("style_json = ?")
                params.append(style_json)

            params.append(drawing_id)
            cursor = self._conn.execute(
                f"UPDATE chart_drawings SET {', '.join(fields)} WHERE id = ?",
                params,
            )
            self._conn.commit()
            return cursor.rowcount > 0

        return await self._run_write(_update)

    async def delete_drawing(self, drawing_id: int) -> bool:
        """
        Delete a drawing by id.
        Returns True if the row existed and was deleted; False otherwise.
        """
        def _delete() -> bool:
            assert self._conn is not None
            cursor = self._conn.execute(
                "DELETE FROM chart_drawings WHERE id = ?", (drawing_id,)
            )
            self._conn.commit()
            return cursor.rowcount > 0

        return await self._run_write(_delete)

    async def get_drawing(self, drawing_id: int) -> dict | None:
        """Return a single drawing row by id, or None if not found."""
        return await self._run_read(lambda: self._fetchone(
            "SELECT * FROM chart_drawings WHERE id = ?",
            (drawing_id,),
        ))

    async def list_drawings(self, conid: int) -> list[dict]:
        """
        Return all drawings for an instrument, ordered oldest-first so the
        frontend renders them in insertion order (predictable z-order on load).
        """
        return await self._run_read(lambda: self._fetchall(
            """SELECT * FROM chart_drawings
               WHERE conid = ?
               ORDER BY created_at ASC""",
            (conid,),
        ))
