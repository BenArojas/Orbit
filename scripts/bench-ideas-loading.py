"""Read-only benchmark comparing legacy vs optimized Orbit Ideas loading strategies.

Run simulated IBKR-pacing comparison (no Gateway needed):
    backend/.venv/bin/python scripts/bench-ideas-loading.py

Run live read-only benchmark against IB Gateway (paper 4002 or live 4001, 0 orders):
    backend/.venv/bin/python scripts/bench-ideas-loading.py --live --port 4002
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from ib_async import Contract, ContractDetails
from services.db import DatabaseService
from services.market_assessment import ALL_SYMBOLS, MarketAssessmentService
from services.tws_broker_adapter import TwsBrokerAdapter
from services.tws_data import TwsDataService

logging.getLogger("ib_async").setLevel(logging.CRITICAL)


class PacedSimIB:
    """Models real IBKR TWS pacing: ~1s per reqMatchingSymbols, 120ms contract details, 250ms history/head."""

    def __init__(self) -> None:
        self.calls = {"matching": 0, "details": 0, "head": 0, "history": 0}
        self._match_lock = asyncio.Lock()
        self._conids = {sym: 1000 + i for i, sym in enumerate(ALL_SYMBOLS)}
        self._by_id = {v: k for k, v in self._conids.items()}

    def isConnected(self) -> bool:
        return True

    def managedAccounts(self) -> list[str]:
        return ["DU123456"]

    async def reqMatchingSymbolsAsync(self, symbol: str):
        async with self._match_lock:
            self.calls["matching"] += 1
            await asyncio.sleep(0.35)
        cid = self._conids.get(symbol.upper(), 9000)
        return [NS(contract=Contract(conId=cid, symbol=symbol.upper(), secType="STK")),
                NS(contract=Contract(conId=cid + 5000, symbol=f"{symbol.upper()}X", secType="STK"))]

    async def reqContractDetailsAsync(self, contract: Contract):
        self.calls["details"] += 1
        await asyncio.sleep(0.06)
        sym = (contract.symbol or self._by_id.get(contract.conId, "SPY")).upper()
        cid = contract.conId or self._conids.get(sym, 9000)
        return [ContractDetails(
            contract=Contract(conId=cid, symbol=sym, secType="STK", exchange="SMART",
                              primaryExchange="ARCA", currency="USD"),
            longName=f"{sym} ETF", minTick=0.01,
        )]

    async def reqHeadTimeStampAsync(self, contract: Contract, **_kw):
        self.calls["head"] += 1
        await asyncio.sleep(0.18)
        return datetime(2010, 1, 4, tzinfo=timezone.utc)

    async def reqHistoricalDataAsync(self, contract: Contract, **_kw):
        self.calls["history"] += 1
        await asyncio.sleep(0.20)
        today = date.today()
        return [NS(date=today - timedelta(days=i + 1), open=100, high=102, low=99, close=101, volume=1000)
                for i in range(260)][::-1]


async def run_simulated() -> dict:
    out = {}
    for label, use_optimized in (("legacy_unoptimized", False), ("optimized_cached", True)):
        with tempfile.TemporaryDirectory() as d:
            db = DatabaseService(f"{d}/bench.db")
            await db.initialize()
            adapter = TwsBrokerAdapter()
            sim = PacedSimIB()
            adapter._ib = sim
            adapter._state = "connected"
            adapter._connected_port = 4002
            data = TwsDataService(adapter, db)
            if not use_optimized:
                adapter._reads.resolve_us_stock = None  # force legacy reqMatchingSymbols fan-out
                orig_hist = data.history
                async def legacy_bars(conid, period="1y", bar="1d", outside_rth=False):
                    adapter._history_cache.clear()
                    return await orig_hist(conid, period=period, bar=bar, outside_rth=outside_rth, include_earliest=True)
                data.history_bars = legacy_bars
            svc = MarketAssessmentService(data)
            t0 = time.perf_counter()
            first = await svc.get_assessment()
            cold_ms = round((time.perf_counter() - t0) * 1000, 1)
            svc._cache.clear()
            t1 = time.perf_counter()
            await svc.get_assessment()
            warm_ms = round((time.perf_counter() - t1) * 1000, 1)
            out[label] = {
                "cold_market_assessment_ms": cold_ms,
                "warm_recheck_ms": warm_ms,
                "sectors_available": first.participation.available,
                "ibkr_calls": dict(sim.calls),
            }
            await db.close()
    return out


async def run_live(port: int) -> dict:
    with tempfile.TemporaryDirectory() as d:
        db = DatabaseService(f"{d}/bench-live.db")
        await db.initialize()
        adapter = TwsBrokerAdapter()
        await adapter.connect("127.0.0.1", port, 1)
        try:
            data = TwsDataService(adapter, db)
            t_idx = time.perf_counter()
            idx_conids = await asyncio.gather(*(data.get_conid(s, sec_type="STK") for s in ("SPY", "QQQ", "IWM")))
            idx_ms = round((time.perf_counter() - t_idx) * 1000, 1)

            svc = MarketAssessmentService(data)
            t0 = time.perf_counter()
            res = await svc.get_assessment()
            cold_ms = round((time.perf_counter() - t0) * 1000, 1)
            svc._cache.clear()
            t1 = time.perf_counter()
            await svc.get_assessment()
            warm_ms = round((time.perf_counter() - t1) * 1000, 1)
            return {
                "mode": "live_gateway_readonly",
                "port": port,
                "index_conids": dict(zip(("SPY", "QQQ", "IWM"), idx_conids)),
                "index_resolve_ms": idx_ms,
                "cold_market_assessment_ms": cold_ms,
                "warm_recheck_ms": warm_ms,
                "sectors_available": f"{res.participation.available}/{res.participation.total}",
                "status": res.status,
                "posture": res.posture,
            }
        finally:
            await adapter.disconnect()
            await db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--port", type=int, default=4002)
    args = parser.parse_args()
    result = asyncio.run(run_live(args.port) if args.live else run_simulated())
    print(json.dumps(result, indent=2))
