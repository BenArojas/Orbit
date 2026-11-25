"""SQLite preferences persistence."""
import logging
import sqlite3
from datetime import datetime

log = logging.getLogger("parallax.db")

DEFAULT_PULSE_ITEMS: tuple[tuple[str, str, str], ...] = (
    ("SPX", "SPX", ""),
    ("SPY", "SPY", ""),
    ("QQQ", "QQQ", ""),
    ("DIA", "DIA", ""),
    ("IWM", "IWM", ""),
    ("BTC", "BTC", ""),
    ("ETH", "ETH", ""),
    ("Gold", "XAUUSD", ""),
    ("Silver", "XAGUSD", ""),
    ("USO", "USO", ""),
    ("TLT", "TLT", ""),
    ("USD/ILS", "USD.ILS", ""),
)

class DbPreferences:
    async def get_setting(self, key: str, default: str | None = None) -> str | None:
        """
        Get a single setting value by key.
        Returns the default if the key doesn't exist.
        """
        row = await self._run_read(
            lambda: self._fetchone(
                "SELECT value FROM settings WHERE key = ?",
                (key,),
            )
        )
        return row["value"] if row else default

    async def get_all_settings(self) -> dict[str, str]:
        """Get all settings as a key→value dictionary."""
        rows = await self._run_read(lambda: self._fetchall(
            "SELECT key, value FROM settings"
        ))
        return {row["key"]: row["value"] for row in rows}

    async def set_setting(self, key: str, value: str) -> None:
        """
        Save a setting. If the key already exists, update it.
        Uses SQLite's "upsert" — insert if new, update if exists.
        """
        def _upsert() -> None:
            self._execute(
                """INSERT INTO settings (key, value, updated_at)
                   VALUES (?, ?, datetime('now'))
                   ON CONFLICT(key) DO UPDATE SET value = ?, updated_at = datetime('now')""",
                (key, value, value),
            )
            assert self._conn is not None
            self._conn.commit()

        await self._run_write(_upsert)

    async def delete_setting(self, key: str) -> bool:
        """Delete a setting. Returns True if it existed."""
        def _delete() -> bool:
            cursor = self._execute(
                "DELETE FROM settings WHERE key = ?", (key,)
            )
            assert self._conn is not None
            self._conn.commit()
            return cursor.rowcount > 0

        return await self._run_write(_delete)

    # ── Fibonacci Config (Branch 3) ─────────────────────────────
    #
    # User-editable fib scoring weights live in the generic `settings`
    # table under key="fib_weights" as a JSON blob. We keep the
    # JSON-serialization concern inside these helpers so callers can
    # work with plain dicts.

    _FIB_WEIGHTS_SETTING_KEY = "fib_weights"

    async def get_fib_weights(
        self, defaults: dict[str, float]
    ) -> dict[str, float]:
        """
        Return the persisted Fibonacci scoring weights, or `defaults` if
        no row has been stored yet (or the stored JSON is corrupt).

        On any parse error this falls back to defaults rather than
        raising — the scorer must never blow up because settings are
        malformed; the user can re-save valid weights to recover.
        """
        import json as _json

        raw = await self.get_setting(self._FIB_WEIGHTS_SETTING_KEY)
        if raw is None:
            return dict(defaults)
        try:
            data = _json.loads(raw)
        except (ValueError, TypeError):
            log.warning(
                "fib_weights setting is corrupt JSON — falling back to defaults"
            )
            return dict(defaults)
        if not isinstance(data, dict):
            log.warning(
                "fib_weights setting is not a JSON object — falling back to defaults"
            )
            return dict(defaults)
        # Coerce values to float, drop unknown keys, keep defaults for
        # any missing factor name so the result is always complete.
        out: dict[str, float] = dict(defaults)
        for k, v in data.items():
            if k not in defaults:
                continue
            try:
                out[k] = float(v)
            except (TypeError, ValueError):
                continue
        return out

    async def set_fib_weights(self, weights: dict[str, float]) -> None:
        """
        Persist the Fibonacci scoring weights as JSON.

        This is a low-level write — validation (range, sum, factor
        names) happens in the router/service layer before reaching here.
        """
        import json as _json

        payload = _json.dumps(weights, sort_keys=True)
        await self.set_setting(self._FIB_WEIGHTS_SETTING_KEY, payload)

    async def get_pulse_config(self) -> list[dict]:
        """
        Return all pulse-bar items in display order (left → right).

        Each row is a plain dict: {position, label, resolve, sec_type}.
        `sec_type` defaults to "" when unset (unset means "no hint",
        resolver uses its STK-then-unfiltered fallback chain).
        If the table is empty (first run before seed), returns [].
        """
        return await self._run_read(lambda: self._fetchall(
            "SELECT position, label, resolve, sec_type "
            "FROM pulse_config ORDER BY position ASC",
        ))

    async def replace_pulse_config(
        self, items: list[tuple[str, str, str]],
    ) -> None:
        """
        Replace the entire pulse-bar config atomically.

        `items` is a list of (label, resolve, sec_type) tuples in the
        desired display order. `sec_type` is an optional IBKR secType
        hint — pass "" when not needed. Positions are re-indexed from 0
        on every write so the caller never has to think about holes.
        We run DELETE + INSERT inside one transaction so a failure
        mid-write can't leave the bar empty.
        """
        def _replace() -> None:
            assert self._conn is not None
            try:
                self._conn.execute("BEGIN")
                self._conn.execute("DELETE FROM pulse_config")
                self._conn.executemany(
                    "INSERT INTO pulse_config "
                    "(position, label, resolve, sec_type) VALUES (?, ?, ?, ?)",
                    [
                        (i, label, resolve, sec_type)
                        for i, (label, resolve, sec_type) in enumerate(items)
                    ],
                )
                self._conn.commit()
            except sqlite3.Error:
                self._conn.rollback()
                raise

        await self._run_write(_replace)

    async def reset_pulse_config(self) -> list[dict]:
        """
        Reset the pulse bar to DEFAULT_PULSE_ITEMS and return the new list.
        Used by POST /pulse-config/reset.
        """
        await self.replace_pulse_config(list(DEFAULT_PULSE_ITEMS))
        return await self.get_pulse_config()

    # ── Seed default settings ────────────────────────────────

    async def seed_defaults(self) -> None:
        """
        Insert default settings if they don't exist yet.
        Called once during app startup, after tables are created.
        """
        defaults = {
            "scan_interval": "300",           # Global scanner interval (seconds) — matches frontend key
            "default_timeframe": "1D",        # Default chart timeframe
            "default_period": "3M",           # Default chart period
            "notifications_enabled": "true",  # Phase 6.5: global desktop notification toggle
            "theme_mode": "dark",             # Phase 8.9+: 'dark' | 'light'
            # D57: owner sector-ETF overrides (JSON {symbol: ETF}). IBKR maps
            # IREN to XLF from its category; the owner classifies it as a
            # neocloud, so WGMI wins.
            "orbit.sector_etf_overrides": '{"IREN": "WGMI"}',
        }
        for key, value in defaults.items():
            existing = await self.get_setting(key)
            if existing is None:
                await self.set_setting(key, value)
                log.info("Seeded default setting: %s = %s", key, value)

        # Seed pulse config only if the table is empty. Users who have
        # already customized their bar keep their layout across restarts.
        existing_pulse = await self.get_pulse_config()
        if not existing_pulse:
            await self.replace_pulse_config(list(DEFAULT_PULSE_ITEMS))
            log.info("Seeded default pulse config (%d items)", len(DEFAULT_PULSE_ITEMS))
