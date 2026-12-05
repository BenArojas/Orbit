"""Unit tests for SQLite persistent daily bars, contract metadata, and delta-fetch."""
import asyncio
from datetime import date, datetime, timedelta, timezone

from services.db import DatabaseService
from services.tws_history_cache import fetch_daily_with_sqlite


def _bars(start: date, count: int, base: float = 100.0) -> list[dict]:
    out = []
    d = start
    while len(out) < count:
        if d.weekday() < 5:
            ts = int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() * 1000)
            out.append({"t": ts, "o": base, "h": base + 2, "l": base - 1, "c": base + 1, "v": 1000.0})
        d += timedelta(days=1)
    return out


async def test_sqlite_history_and_contract_metadata_persist_across_restart(tmp_path):
    db_path = str(tmp_path / "hist.db")
    db = DatabaseService(db_path)
    await db.initialize()
    meta = {
        "source": "tws", "conid": 756733, "symbol": "SPY", "ticker": "SPY",
        "companyHeader": "SPDR S&P 500", "secType": "STK", "assetClass": "STK",
        "currency": "USD", "listingExchange": "ARCA", "exchange": "SMART",
        "min_tick": 0.01,
    }
    await db.upsert_contract_metadata(meta, earliest_at=1262563200000)
    await db.upsert_daily_bars(756733, _bars(date(2025, 11, 1), 260))
    await db.close()

    reopened = DatabaseService(db_path)
    await reopened.initialize()
    loaded_meta = await reopened.find_cached_us_stock("spy")
    assert loaded_meta is not None and loaded_meta["conid"] == 756733
    assert loaded_meta["_earliest_at"] == 1262563200000
    series = await reopened.load_daily_bars(756733)
    assert len(series.bars) == 260
    assert series.earliest_at == 1262563200000
    await reopened.close()


async def test_fetch_daily_with_sqlite_uses_delta_and_refetches_on_split(tmp_path):
    db = DatabaseService(str(tmp_path / "delta.db"))
    await db.initialize()
    # Seed 270 trading days ending Wed Dec 2, 2026
    seeded = _bars(date(2025, 11, 10), 275, base=100.0)
    seeded = [b for b in seeded if datetime.fromtimestamp(b["t"] / 1000, timezone.utc).date() <= date(2026, 12, 2)]
    await db.upsert_daily_bars(101, seeded)

    now = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)  # Saturday; last closed = Dec 4
    requested: list[str] = []

    async def _fetch_normal(dur: str) -> list[dict]:
        requested.append(dur)
        return _bars(date(2026, 11, 30), 5, base=100.0)

    merged = await fetch_daily_with_sqlite(db, 101, "1 Y", now, _fetch_normal)
    assert len(requested) == 1 and requested[0].endswith("D")  # Delta fetch, not full 1 Y!
    assert datetime.fromtimestamp(merged[-1]["t"] / 1000, timezone.utc).date() == date(2026, 12, 4)

    # Next call on same session requires 0 IBKR calls
    requested.clear()
    warm = await fetch_daily_with_sqlite(db, 101, "1 Y", now, _fetch_normal)
    assert requested == [] and len(warm) == len(merged)

    # Simulate retroactive 2-for-1 split on a new session
    next_now = datetime(2026, 12, 8, 22, 0, tzinfo=timezone.utc)
    split_calls: list[str] = []

    async def _fetch_split(dur: str) -> list[dict]:
        split_calls.append(dur)
        if dur.endswith("D"):
            return _bars(date(2026, 12, 1), 6, base=50.0)  # 50 vs cached 100 -> split!
        return _bars(date(2025, 11, 10), 275, base=50.0)

    replaced = await fetch_daily_with_sqlite(db, 101, "1 Y", next_now, _fetch_split)
    assert len(split_calls) == 2 and split_calls[1] == "1 Y"
    assert replaced[0]["c"] == 51.0
    await db.close()


async def test_intraday_partial_bar_not_persisted_and_long_gap_split_replaces_cache(tmp_path):
    db = DatabaseService(str(tmp_path / "intraday.db"))
    await db.initialize()
    # During RTH on Fri Dec 4, last_completed_session_date is Thu Dec 3.
    rth_fri = datetime(2026, 12, 4, 16, 0, tzinfo=timezone.utc)
    intraday_bars = [
        b for b in _bars(date(2025, 12, 1), 270, base=100.0)
        if datetime.fromtimestamp(b["t"] / 1000, timezone.utc).date() <= date(2026, 12, 3)
    ]
    fri_ts = int(datetime(2026, 12, 4, tzinfo=timezone.utc).timestamp() * 1000)
    intraday_bars.append({"t": fri_ts, "o": 100.0, "h": 101.0, "l": 9.0, "c": 10.0, "v": 100.0})

    await fetch_daily_with_sqlite(db, 202, "1 Y", rth_fri, lambda _dur: asyncio.sleep(0, result=intraday_bars))
    stored = await db.load_daily_bars(202)
    assert stored.last_bar_date == "2026-12-03"  # Partial Friday bar NOT written!

    # Long gap (>30 days) with 2-for-1 split must replace old $100 bars cleanly
    await db.upsert_daily_bars(303, _bars(date(2025, 11, 1), 200, base=100.0))
    now_dec = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
    split_bars = _bars(date(2026, 10, 1), 45, base=50.0)
    await fetch_daily_with_sqlite(db, 303, "2 M", now_dec, lambda _dur: asyncio.sleep(0, result=split_bars))
    after = await db.load_daily_bars(303)
    assert all(b["c"] == 51.0 for b in after.bars)  # No mixed $100 + $50 rows!

    # Ambiguous symbol in SQLite must return None rather than LIMIT 1
    meta_a = {"conid": 1001, "symbol": "DUP", "secType": "STK", "currency": "USD", "listingExchange": "NYSE"}
    meta_b = {"conid": 1002, "symbol": "DUP", "secType": "STK", "currency": "USD", "listingExchange": "NASDAQ"}
    await db.upsert_contract_metadata(meta_a)
    await db.upsert_contract_metadata(meta_b)
    assert await db.find_cached_us_stock("DUP") is None
    await db.close()
