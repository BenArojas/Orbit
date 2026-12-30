"""SQLite persistence mixin for Themes custom baskets, thresholds, trims, and snapshots."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from uuid import uuid4

from constants.themes_catalog import (
    DEFAULT_BREADTH_FLOOR_PCT,
    DEFAULT_ENTRY_MAX_ATR,
    DEFAULT_MIN_AVG_DOLLAR_VOL,
    DEFAULT_MIN_PRICE_USD,
    DEFAULT_TRIM_MIN_ATR,
)


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean_symbols(symbols: list[str]) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in symbols:
        sym = raw.strip().upper()
        if sym and sym not in seen:
            seen.add(sym)
            cleaned.append(sym)
    return cleaned


def _make_custom_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:28] or "theme"
    return f"custom_{slug}_{uuid4().hex[:6]}"


class DbThemes:
    """Mixin for DatabaseService managing Themes tables."""

    async def get_theme_thresholds(self) -> dict:
        def _read() -> dict:
            row = self._fetchone("SELECT * FROM theme_thresholds WHERE id = 1")
            if not row:
                return {
                    "entry_max_atr": DEFAULT_ENTRY_MAX_ATR,
                    "trim_min_atr": DEFAULT_TRIM_MIN_ATR,
                    "breadth_floor_pct": DEFAULT_BREADTH_FLOOR_PCT,
                    "min_price_usd": DEFAULT_MIN_PRICE_USD,
                    "min_avg_dollar_vol": DEFAULT_MIN_AVG_DOLLAR_VOL,
                }
            return {
                "entry_max_atr": float(row["entry_max_atr"]),
                "trim_min_atr": float(row["trim_min_atr"]),
                "breadth_floor_pct": float(row["breadth_floor_pct"]),
                "min_price_usd": float(row["min_price_usd"]),
                "min_avg_dollar_vol": float(row["min_avg_dollar_vol"]),
            }
        return await self._run_read(_read)

    async def save_theme_thresholds(self, data: dict) -> dict:
        now = _utc_iso()

        def _write() -> None:
            with self._conn:
                self._conn.execute(
                    """INSERT INTO theme_thresholds
                       (id, entry_max_atr, trim_min_atr, breadth_floor_pct,
                        min_price_usd, min_avg_dollar_vol, updated_at)
                       VALUES (1, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(id) DO UPDATE SET
                         entry_max_atr=excluded.entry_max_atr,
                         trim_min_atr=excluded.trim_min_atr,
                         breadth_floor_pct=excluded.breadth_floor_pct,
                         min_price_usd=excluded.min_price_usd,
                         min_avg_dollar_vol=excluded.min_avg_dollar_vol,
                         updated_at=excluded.updated_at""",
                    (
                        data["entry_max_atr"], data["trim_min_atr"],
                        data["breadth_floor_pct"], data["min_price_usd"],
                        data["min_avg_dollar_vol"], now,
                    ),
                )
        await self._run_write(_write)
        return await self.get_theme_thresholds()

    async def list_custom_themes(self) -> list[dict]:
        def _read() -> list[dict]:
            rows = self._fetchall("SELECT * FROM custom_themes ORDER BY created_at DESC")
            return [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "benchmark_symbol": r["benchmark_symbol"],
                    "symbols": json.loads(r["symbols_json"]),
                    "created_at": r["created_at"],
                    "updated_at": r["updated_at"],
                }
                for r in rows
            ]
        return await self._run_read(_read)

    async def create_custom_theme(
        self, name: str, symbols: list[str], benchmark_symbol: str | None = None
    ) -> dict:
        cleaned = _clean_symbols(symbols)
        bench = benchmark_symbol.strip().upper() if benchmark_symbol and benchmark_symbol.strip() else None
        tid = _make_custom_id(name)
        now = _utc_iso()

        def _write() -> None:
            with self._conn:
                self._conn.execute(
                    """INSERT INTO custom_themes
                       (id, name, benchmark_symbol, symbols_json, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (tid, name.strip(), bench, json.dumps(cleaned), now, now),
                )
        await self._run_write(_write)
        return {
            "id": tid, "name": name.strip(), "benchmark_symbol": bench,
            "symbols": cleaned, "created_at": now, "updated_at": now,
        }

    async def update_custom_theme(
        self, theme_id: str, name: str, symbols: list[str], benchmark_symbol: str | None = None
    ) -> dict | None:
        cleaned = _clean_symbols(symbols)
        bench = benchmark_symbol.strip().upper() if benchmark_symbol and benchmark_symbol.strip() else None
        now = _utc_iso()

        def _write() -> dict | None:
            row = self._fetchone("SELECT created_at FROM custom_themes WHERE id = ?", (theme_id,))
            if not row:
                return None
            with self._conn:
                self._conn.execute(
                    """UPDATE custom_themes
                       SET name = ?, benchmark_symbol = ?, symbols_json = ?, updated_at = ?
                       WHERE id = ?""",
                    (name.strip(), bench, json.dumps(cleaned), now, theme_id),
                )
            return {
                "id": theme_id, "name": name.strip(), "benchmark_symbol": bench,
                "symbols": cleaned, "created_at": row["created_at"], "updated_at": now,
            }
        return await self._run_write(_write)

    async def delete_custom_theme(self, theme_id: str) -> bool:
        def _write() -> bool:
            with self._conn:
                cur = self._conn.execute("DELETE FROM custom_themes WHERE id = ?", (theme_id,))
            return cur.rowcount > 0
        return await self._run_write(_write)

    async def record_theme_trim(
        self,
        symbol: str,
        trimmed_pct: float,
        price: float,
        *,
        theme_id: str | None = None,
        atr_from_sma50: float | None = None,
        note: str = "",
    ) -> dict:
        sym = symbol.strip().upper()
        now = _utc_iso()

        def _write() -> dict:
            with self._conn:
                cur = self._conn.execute(
                    """INSERT INTO theme_trim_events
                       (symbol, theme_id, trimmed_pct, price, atr_from_sma50, note, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (sym, theme_id, trimmed_pct, price, atr_from_sma50, note.strip(), now),
                )
                row_id = int(cur.lastrowid)
            return {
                "id": row_id, "symbol": sym, "theme_id": theme_id,
                "trimmed_pct": trimmed_pct, "price": price,
                "atr_from_sma50": atr_from_sma50, "note": note.strip(), "created_at": now,
            }
        return await self._run_write(_write)

    async def list_theme_trims(self) -> list[dict]:
        def _read() -> list[dict]:
            return self._fetchall(
                "SELECT * FROM theme_trim_events ORDER BY created_at DESC LIMIT 500"
            )
        return await self._run_read(_read)

    async def list_latest_broker_positions(self) -> list[dict]:
        """Read latest stored stock positions from broker_position_baselines."""
        def _read() -> list[dict]:
            row = self._fetchone(
                "SELECT payload FROM broker_position_baselines ORDER BY observed_at DESC LIMIT 1"
            )
            if not row:
                return []
            try:
                parsed = json.loads(row["payload"])
            except (TypeError, ValueError):
                return []
            return parsed if isinstance(parsed, list) else []
        return await self._run_read(_read)

    async def count_real_sell_trims_by_symbol(self) -> dict[str, int]:
        """Count distinct real partial-sell orders from broker_executions and engine_events."""
        def _read() -> dict[str, int]:
            order_keys: dict[str, set[str]] = {}
            for row in self._fetchall("SELECT execution_id, payload_json FROM broker_executions"):
                try:
                    data = json.loads(row["payload_json"])
                except (TypeError, ValueError):
                    continue
                side = str(data.get("side") or "").upper()
                sec = str(data.get("sec_type") or data.get("secType") or "STK").upper()
                sym = str(data.get("symbol") or "").strip().upper()
                if not sym or sec != "STK" or side not in {"SLD", "SELL"}:
                    continue
                oid = data.get("order_id") or data.get("perm_id") or row["execution_id"]
                order_keys.setdefault(sym, set()).add(f"exec:{oid}")
            for row in self._fetchall(
                "SELECT e.event_id, p.payload FROM engine_events e "
                "JOIN engine_plans p ON p.id = e.plan_id WHERE e.kind = 'partial_trim'"
            ):
                try:
                    sym = str(json.loads(row["payload"]).get("draft", {}).get("symbol") or "").upper()
                except (TypeError, ValueError):
                    continue
                if sym:
                    order_keys.setdefault(sym, set()).add(f"evt:{row['event_id']}")
            return {sym: len(keys) for sym, keys in order_keys.items()}
        return await self._run_read(_read)

    async def active_orbit_plan_by_symbol(self) -> dict[str, str]:
        """Map active Orbit stock trade symbols to their plan_id for live trim routing."""
        def _read() -> dict[str, str]:
            mapping: dict[str, str] = {}
            rows = self._fetchall(
                "SELECT t.plan_id, t.payload AS trade_json, p.payload AS plan_json "
                "FROM engine_trades t JOIN engine_plans p ON p.id = t.plan_id"
            )
            for row in rows:
                try:
                    trade = json.loads(row["trade_json"])
                    draft = json.loads(row["plan_json"]).get("draft") or {}
                except (TypeError, ValueError):
                    continue
                status = str(trade.get("status") or "").lower()
                if status in {"closed", "canceled", "expired"}:
                    continue
                sym = str(draft.get("symbol") or "").strip().upper()
                if sym and draft.get("instrument", "stock") == "stock":
                    mapping[sym] = str(row["plan_id"])
            return mapping
        return await self._run_read(_read)

    async def upsert_theme_weekly_snapshot(
        self, iso_week: str, theme_id: str, rank: int, rs_score: int, above_sma50: bool
    ) -> None:
        now = _utc_iso()

        def _write() -> None:
            with self._conn:
                self._conn.execute(
                    """INSERT INTO theme_weekly_snapshots
                       (iso_week, theme_id, rank, rs_score, above_sma50, recorded_at)
                       VALUES (?, ?, ?, ?, ?, ?)
                       ON CONFLICT(iso_week, theme_id) DO UPDATE SET
                         rank=excluded.rank, rs_score=excluded.rs_score,
                         above_sma50=excluded.above_sma50, recorded_at=excluded.recorded_at""",
                    (iso_week, theme_id, rank, rs_score, int(above_sma50), now),
                )
        await self._run_write(_write)
