"""SQLite persistence mixin for completed daily bars and contract metadata cache."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class CachedBarSeries:
    conid: int
    bars: list[dict]
    last_bar_date: str | None
    earliest_at: int | None


def _bar_day_str(bar: dict) -> str:
    return datetime.fromtimestamp(bar["t"] / 1000, timezone.utc).date().isoformat()


class DbHistoryStore:
    """Persistent completed-daily-bar and contract-metadata store mixed into DatabaseService."""

    async def load_daily_bars(self, conid: int, *, since_date: str | None = None) -> CachedBarSeries:
        def _read() -> CachedBarSeries:
            if since_date:
                rows = self._fetchall(
                    """SELECT bar_date, ts_ms, open, high, low, close, volume
                       FROM market_bars_daily
                       WHERE conid = ? AND bar_date >= ?
                       ORDER BY bar_date ASC""",
                    (conid, since_date),
                )
            else:
                rows = self._fetchall(
                    """SELECT bar_date, ts_ms, open, high, low, close, volume
                       FROM market_bars_daily
                       WHERE conid = ?
                       ORDER BY bar_date ASC""",
                    (conid,),
                )
            meta_row = self._fetchone(
                "SELECT earliest_at FROM contract_metadata_cache WHERE conid = ?",
                (conid,),
            )
            bars = [
                {"t": r["ts_ms"], "o": r["open"], "h": r["high"],
                 "l": r["low"], "c": r["close"], "v": r["volume"]}
                for r in rows
            ]
            last_day = rows[-1]["bar_date"] if rows else None
            earliest = meta_row["earliest_at"] if meta_row else None
            return CachedBarSeries(conid=conid, bars=bars, last_bar_date=last_day, earliest_at=earliest)

        return await self._run_read(_read)

    async def upsert_daily_bars(self, conid: int, bars: list[dict], *, earliest_at: int | None = None) -> None:
        if not bars and earliest_at is None:
            return

        def _write() -> None:
            assert self._conn is not None
            with self._conn:
                if bars:
                    self._conn.executemany(
                        """INSERT INTO market_bars_daily
                           (conid, bar_date, ts_ms, open, high, low, close, volume)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                           ON CONFLICT(conid, bar_date) DO UPDATE SET
                             ts_ms=excluded.ts_ms, open=excluded.open, high=excluded.high,
                             low=excluded.low, close=excluded.close, volume=excluded.volume""",
                        [
                            (conid, _bar_day_str(b), int(b["t"]), float(b["o"]), float(b["h"]),
                             float(b["l"]), float(b["c"]), float(b["v"]))
                            for b in bars
                        ],
                    )
                if earliest_at is not None:
                    self._conn.execute(
                        "UPDATE contract_metadata_cache SET earliest_at = ? WHERE conid = ?",
                        (int(earliest_at), conid),
                    )

        await self._run_write(_write)

    async def replace_daily_bars(self, conid: int, bars: list[dict], *, earliest_at: int | None = None) -> None:
        def _write() -> None:
            assert self._conn is not None
            with self._conn:
                self._conn.execute("DELETE FROM market_bars_daily WHERE conid = ?", (conid,))
                if bars:
                    self._conn.executemany(
                        """INSERT INTO market_bars_daily
                           (conid, bar_date, ts_ms, open, high, low, close, volume)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        [
                            (conid, _bar_day_str(b), int(b["t"]), float(b["o"]), float(b["h"]),
                             float(b["l"]), float(b["c"]), float(b["v"]))
                            for b in bars
                        ],
                    )
                if earliest_at is not None:
                    self._conn.execute(
                        "UPDATE contract_metadata_cache SET earliest_at = ? WHERE conid = ?",
                        (int(earliest_at), conid),
                    )

        await self._run_write(_write)

    async def get_cached_contract_metadata(self, conid: int) -> dict | None:
        def _read() -> dict | None:
            row = self._fetchone(
                "SELECT metadata_json, earliest_at FROM contract_metadata_cache WHERE conid = ?",
                (conid,),
            )
            if not row:
                return None
            meta = json.loads(row["metadata_json"])
            if row["earliest_at"] is not None:
                meta["_earliest_at"] = row["earliest_at"]
            return meta

        return await self._run_read(_read)

    async def find_cached_contract(self, symbol: str, sec_type: str, currency: str = "USD") -> dict | None:
        target = symbol.strip().upper()
        if not target:
            return None

        def _read() -> dict | None:
            rows = self._fetchall(
                """SELECT metadata_json, earliest_at FROM contract_metadata_cache
                   WHERE symbol = ? AND sec_type = ? AND currency = ?
                   LIMIT 2""",
                (target, sec_type.upper(), currency.upper()),
            )
            if len(rows) != 1:
                return None
            row = rows[0]
            meta = json.loads(row["metadata_json"])
            if row["earliest_at"] is not None:
                meta["_earliest_at"] = row["earliest_at"]
            return meta

        return await self._run_read(_read)

    async def find_cached_us_stock(self, symbol: str) -> dict | None:
        return await self.find_cached_contract(symbol, "STK", "USD")

    async def list_cached_us_stocks_with_bars(self, *, min_bars: int = 64) -> list[dict]:
        """Return cached US stocks that have at least `min_bars` completed daily bars."""
        def _read() -> list[dict]:
            rows = self._fetchall(
                """SELECT c.conid, c.symbol, c.metadata_json, COUNT(b.bar_date) AS bar_count
                   FROM contract_metadata_cache c
                   JOIN market_bars_daily b ON b.conid = c.conid
                   WHERE c.sec_type = 'STK' AND c.currency = 'USD'
                   GROUP BY c.conid
                   HAVING bar_count >= ?
                   ORDER BY c.symbol ASC""",
                (min_bars,),
            )
            results: list[dict] = []
            for row in rows:
                meta = json.loads(row["metadata_json"])
                bars = self._fetchall(
                    """SELECT ts_ms, open, high, low, close, volume
                       FROM market_bars_daily
                       WHERE conid = ?
                       ORDER BY bar_date ASC""",
                    (row["conid"],),
                )
                results.append({
                    "conid": int(row["conid"]),
                    "symbol": str(row["symbol"]).upper(),
                    "company_name": meta.get("companyHeader") or row["symbol"],
                    "sector": meta.get("industry") or meta.get("sector_etf"),
                    "sector_mapping_status": meta.get("sector_mapping_status"),
                    "bars": [
                        {"t": b["ts_ms"], "o": b["open"], "h": b["high"],
                         "l": b["low"], "c": b["close"], "v": b["volume"]}
                        for b in bars
                    ],
                })
            return results

        return await self._run_read(_read)

    async def upsert_contract_metadata(self, metadata: dict, *, earliest_at: int | None = None) -> None:
        conid = int(metadata["conid"])
        clean = {k: v for k, v in metadata.items() if not k.startswith("_")}
        now = datetime.now(timezone.utc).isoformat()

        def _write() -> None:
            assert self._conn is not None
            with self._conn:
                self._conn.execute(
                    """INSERT INTO contract_metadata_cache
                       (conid, symbol, sec_type, currency, primary_exchange, earliest_at, metadata_json, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(conid) DO UPDATE SET
                         symbol=excluded.symbol, sec_type=excluded.sec_type,
                         currency=excluded.currency, primary_exchange=excluded.primary_exchange,
                         earliest_at=COALESCE(excluded.earliest_at, contract_metadata_cache.earliest_at),
                         metadata_json=excluded.metadata_json, updated_at=excluded.updated_at""",
                    (
                        conid,
                        str(clean.get("symbol") or "").upper(),
                        str(clean.get("secType") or ""),
                        str(clean.get("currency") or ""),
                        str(clean.get("listingExchange") or ""),
                        int(earliest_at) if earliest_at is not None else None,
                        json.dumps(clean),
                        now,
                    ),
                )

        await self._run_write(_write)
