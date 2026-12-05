"""Before/after benchmark suite for Orbit's IBKR data and order critical paths.

Usage:
    # Deterministic paced IBKR simulation (works offline / weekends):
    backend/.venv/bin/python scripts/bench-orbit-speed.py --sim --out /tmp/before.json

    # Read-only live IB Gateway benchmark (0 broker orders ever submitted):
    backend/.venv/bin/python scripts/bench-orbit-speed.py --live --port 4002 --out /tmp/before-live.json

    # Side-by-side comparison table:
    backend/.venv/bin/python scripts/bench-orbit-speed.py --compare /tmp/before.json /tmp/after.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from ib_async import Contract, ContractDetails
from models.plan_engine import PlanDraft
from services.db import DatabaseService
from services.ideas_chart import history_or_empty
from services.live_snapshot import build_live_snapshot
from services.market_assessment import ALL_SYMBOLS, MarketAssessmentService
from services.options import OptionService
from services.plan_engine import PlanEngine
from services.tws_broker_adapter import TwsBrokerAdapter
from services.tws_data import TwsDataService

logging.getLogger("ib_async").setLevel(logging.CRITICAL)
logging.getLogger("services.tws_broker_adapter").setLevel(logging.CRITICAL)

SETUP_SYMBOLS = [
    "AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL", "TSLA", "AVGO", "AMD", "NFLX",
    "JPM", "V", "MA", "UNH", "LLY", "COST", "HD", "CRM", "ORCL", "PLTR",
]


class _Event:
    def __init__(self) -> None:
        self._handlers: list = []

    def __iadd__(self, handler):
        self._handlers.append(handler)
        return self

    def __isub__(self, handler):
        self._handlers = [h for h in self._handlers if h is not handler]
        return self

    def emit(self, *args) -> None:
        for h in list(self._handlers):
            h(*args)


class _SimTicker:
    def __init__(self, contract: Contract, price: float, mdt: int = 1) -> None:
        self.contract = contract
        self.marketDataType = mdt
        self.last = price
        self.close = round(price - 0.50, 2)
        self.open = round(price - 0.25, 2)
        self.high = round(price + 1.00, 2)
        self.low = round(price - 1.00, 2)
        self.bid = round(price - 0.01, 2)
        self.ask = round(price + 0.01, 2)
        self.bidSize = 200.0
        self.askSize = 200.0
        self.volume = 1_500_000.0
        self.time = datetime.now(timezone.utc)
        self.modelGreeks = (
            NS(delta=0.52, gamma=0.04, theta=-0.12, vega=0.18, impliedVol=0.24)
            if contract.secType == "OPT" else None
        )
        self.updateEvent = _Event()


class _SimClient:
    def __init__(self, ib: "PacedSimIB") -> None:
        self._ib = ib
        self._next_id = 100

    def getReqId(self) -> int:
        self._next_id += 1
        return self._next_id

    def reqAccountSummary(self, req_id: int, _group: str, _tags: str) -> None:
        self._ib.calls["account_summary"] += 1
        asyncio.get_running_loop().create_task(self._ib._deliver_account_summary(req_id))

    def cancelAccountSummary(self, _req_id: int) -> None:
        pass


class _SimWrapper:
    def __init__(self) -> None:
        self._futures: dict[int, asyncio.Future] = {}

    def startReq(self, req_id: int) -> asyncio.Future:
        fut = asyncio.get_running_loop().create_future()
        self._futures[req_id] = fut
        return fut

    def resolve(self, req_id: int, value=None) -> None:
        fut = self._futures.pop(req_id, None)
        if fut is not None and not fut.done():
            fut.set_result(value)

    def _endReq(self, req_id: int) -> None:
        self._futures.pop(req_id, None)


class PacedSimIB:
    """Realistic TWS API latency simulator compatible with baseline & Track 1 code."""

    def __init__(self) -> None:
        self.calls: dict[str, int] = {
            "details": 0, "head": 0, "history": 0, "snapshot_ticker": 0,
            "stream_mktdata": 0, "account_summary": 0, "secdef_opt": 0, "place_order": 0,
        }
        self._mdt = 1
        self.client = _SimClient(self)
        self.wrapper = _SimWrapper()
        self.accountSummaryEvent = _Event()
        self.errorEvent = _Event()
        self.disconnectedEvent = _Event()
        self.connectedEvent = _Event()
        self.orderStatusEvent = _Event()
        self.execDetailsEvent = _Event()
        self.positionEvent = _Event()
        self.commissionReportEvent = _Event()
        self.openOrderEvent = _Event()

        all_syms = list(dict.fromkeys([*ALL_SYMBOLS, *SETUP_SYMBOLS]))
        self._conids = {sym: 1000 + i for i, sym in enumerate(all_syms)}
        self._by_id = {cid: sym for sym, cid in self._conids.items()}
        self._opt_conids = {("SPY", "20261218", 600.0, "C"): 90001, ("SPY", "20261218", 600.0, "P"): 90002}
        self._positions = [
            NS(
                account="DU123456",
                contract=Contract(conId=self._conids[sym], symbol=sym, secType="STK", currency="USD"),
                position=50.0,
                avgCost=150.0,
            )
            for sym in SETUP_SYMBOLS[:10]
        ]

    def reset_calls(self) -> None:
        for k in self.calls:
            self.calls[k] = 0

    def isConnected(self) -> bool:
        return True

    def managedAccounts(self) -> list[str]:
        return ["DU123456"]

    def positions(self):
        return list(self._positions)

    def portfolio(self):
        return [
            NS(contract=p.contract, marketPrice=155.0, marketValue=7750.0, unrealizedPNL=250.0, realizedPNL=0.0)
            for p in self._positions
        ]

    def openTrades(self):
        return []

    def reqPnLSingle(self, account: str, _model: str, conid: int):
        return NS(account=account, conId=conid, dailyPnL=42.5)

    def cancelPnLSingle(self, *_args) -> None:
        pass

    def reqMarketDataType(self, mdt: int) -> None:
        self._mdt = mdt

    def reqMktData(self, contract: Contract, _generic: str = "", snapshot: bool = False):
        self.calls["stream_mktdata"] += 1
        ticker = _SimTicker(contract, price=155.0 if contract.secType == "STK" else 4.20, mdt=1)
        async def _tick():
            await asyncio.sleep(0.035)
            ticker.time = datetime.now(timezone.utc)
            ticker.updateEvent.emit(ticker)
        asyncio.get_running_loop().create_task(_tick())
        return ticker

    def cancelMktData(self, _contract: Contract) -> None:
        pass

    async def reqTickersAsync(self, *contracts: Contract):
        self.calls["snapshot_ticker"] += len(contracts)
        # Options time out on delayed-frozen (mdt=4) just like real IBKR TWS!
        if any(c.secType == "OPT" for c in contracts) and self._mdt == 4:
            await asyncio.sleep(0.35)
            return []
        await asyncio.sleep(0.22)
        return [_SimTicker(c, price=155.0 if c.secType == "STK" else 4.20, mdt=1) for c in contracts]

    async def _deliver_account_summary(self, req_id: int) -> None:
        await asyncio.sleep(0.14)
        for tag, val in (
            ("BuyingPower", "120000.00"),
            ("AvailableFunds", "60000.00"),
            ("TotalCashValue", "50000.00"),
            ("NetLiquidation", "100000.00"),
        ):
            self.accountSummaryEvent.emit(NS(account="DU123456", tag=tag, value=val, currency="USD"))
        self.wrapper.resolve(req_id, [])

    async def reqContractDetailsAsync(self, contract: Contract):
        self.calls["details"] += 1
        await asyncio.sleep(0.055)
        if contract.secType == "OPT" or contract.conId in (90001, 90002):
            right = contract.right or ("C" if contract.conId == 90001 else "P")
            cid = contract.conId or self._opt_conids[("SPY", "20261218", 600.0, right)]
            return [ContractDetails(
                contract=Contract(
                    conId=cid, symbol="SPY", secType="OPT", exchange="SMART", primaryExchange="CBOE",
                    currency="USD", lastTradeDateOrContractMonth="20261218", strike=600.0, right=right, multiplier="100",
                ),
                longName=f"SPY 600 {right}", minTick=0.01,
            )]
        sym = (contract.symbol or self._by_id.get(contract.conId, "SPY")).upper()
        cid = contract.conId or self._conids.get(sym, 9999)
        return [ContractDetails(
            contract=Contract(
                conId=cid, symbol=sym, secType="STK", exchange="SMART", primaryExchange="NASDAQ", currency="USD",
            ),
            longName=f"{sym} Inc", minTick=0.01,
        )]

    async def reqSecDefOptParamsAsync(self, _sym: str, _fut: str, _sec: str, _conid: int):
        self.calls["secdef_opt"] += 1
        await asyncio.sleep(0.09)
        return [NS(exchange="SMART", tradingClass="SPY", multiplier="100",
                   expirations=["20261218", "20261224"], strikes=[595.0, 600.0, 605.0])]

    async def reqHeadTimeStampAsync(self, _contract: Contract, **_kw):
        self.calls["head"] += 1
        await asyncio.sleep(0.16)
        return datetime(2015, 1, 2, tzinfo=timezone.utc)

    async def reqHistoricalDataAsync(self, _contract: Contract, durationStr: str = "1 Y", barSizeSetting: str = "1 day", **_kw):
        self.calls["history"] += 1
        await asyncio.sleep(0.18)
        today = date(2026, 12, 4)
        if barSizeSetting == "5 mins":
            base = datetime(2026, 12, 4, 14, 30, tzinfo=timezone.utc)
            return [NS(date=base + timedelta(minutes=5 * i), open=150.0, high=151.0, low=149.5, close=150.5, volume=50000)
                    for i in range(40)]
        days = 750 if "3 Y" in durationStr else (10 if "D" in durationStr else 260)
        if barSizeSetting == "1 week":
            return [NS(date=today - timedelta(weeks=i + 1), open=140.0 + i * 0.05, high=145.0 + i * 0.05,
                       low=138.0 + i * 0.05, close=143.0 + i * 0.05, volume=5_000_000)
                    for i in range(150)][::-1]
        bars = []
        d = today
        while len(bars) < days:
            d -= timedelta(days=1)
            if d.weekday() < 5:
                px = 140.0 + (len(bars) % 30) * 0.4
                bars.append(NS(date=d, open=px, high=px + 2.0, low=px - 1.5, close=px + 0.5, volume=1_000_000))
        return bars[::-1]

    def placeOrder(self, contract: Contract, order):
        self.calls["place_order"] += 1
        return NS(contract=contract, order=order, orderStatus=NS(status="PreSubmitted"), advancedError="")


def _git_meta() -> dict:
    def _run(cmd: list[str]) -> str:
        try:
            return subprocess.check_output(cmd, text=True).strip()
        except Exception:
            return "unknown"
    return {
        "branch": _run(["git", "rev-parse", "--abbrev-ref", "HEAD"]),
        "commit": _run(["git", "rev-parse", "--short", "HEAD"]),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


async def _measure_ms(coro):
    t0 = time.perf_counter()
    res = await coro
    return round((time.perf_counter() - t0) * 1000.0, 2), res


async def _bench_market_and_setups(sim, data, adapter, rth_now, metrics, call_counts):
    sim.reset_calls()
    svc = MarketAssessmentService(data, now=rth_now)
    metrics["market_assessment_cold_ms"], _ = await _measure_ms(svc.get_assessment())
    call_counts["market_assessment_cold"] = dict(sim.calls)
    sim.reset_calls()
    svc._cache.clear()
    metrics["market_assessment_warm_ms"], _ = await _measure_ms(svc.get_assessment())
    call_counts["market_assessment_warm"] = dict(sim.calls)

    conids = [sim._conids[s] for s in SETUP_SYMBOLS]
    async def _scan_one(cid: int):
        await asyncio.gather(
            history_or_empty(data, cid, "3y", "1d", include_earliest=True),
            history_or_empty(data, cid, "3y", "1w", include_earliest=False),
            history_or_empty(data, cid, "2d", "5min", include_earliest=False),
            adapter.get_quote(cid),
        )
    sim.reset_calls()
    metrics["setup_scan_20_cold_ms"], _ = await _measure_ms(asyncio.gather(*(_scan_one(c) for c in conids)))
    call_counts["setup_scan_20_cold"] = dict(sim.calls)
    sim.reset_calls()
    metrics["setup_scan_20_warm_ms"], _ = await _measure_ms(asyncio.gather(*(_scan_one(c) for c in conids)))
    call_counts["setup_scan_20_warm"] = dict(sim.calls)


async def _bench_live_and_options(sim, db, adapter, data, engine, metrics, call_counts):
    sim.reset_calls()
    metrics["live_snapshot_10_holdings_ms"], _ = await _measure_ms(
        build_live_snapshot(engine, db, adapter, data, lambda: True)
    )
    call_counts["live_snapshot_10_holdings"] = dict(sim.calls)

    cold_cid = 55555
    sim._by_id[cold_cid] = "CRWD"
    sim.reset_calls()
    metrics["quote_cold_ms"], _ = await _measure_ms(adapter.get_quote(cold_cid))
    call_counts["quote_cold"] = dict(sim.calls)
    sim.reset_calls()
    metrics["quote_warm_ms"], _ = await _measure_ms(adapter.get_quote(cold_cid))
    call_counts["quote_warm"] = dict(sim.calls)

    opt_svc = OptionService(data)
    spy_cid = sim._conids["SPY"]
    sim.reset_calls()
    metrics["option_pair_ms"], _ = await _measure_ms(opt_svc.contract_pair(spy_cid, "20261218", 600.0))
    call_counts["option_pair"] = dict(sim.calls)


async def _bench_orders_and_restart(sim, db, adapter, rth_now, metrics, call_counts):
    import services.plan_packaging as plan_packaging
    import services.plan_preflight as plan_preflight
    orig_pkg_bounds, orig_pre_bounds = plan_packaging.session_bounds, plan_preflight.session_bounds
    plan_packaging.session_bounds = lambda now_dt: (now_dt - timedelta(hours=1), now_dt + timedelta(hours=5))
    plan_preflight.session_bounds = plan_packaging.session_bounds
    try:
        wall_engine = PlanEngine(db, adapter)
        draft = PlanDraft(
            conid=sim._conids["JPM"], instrument="stock", entry=Decimal("156.00"),
            stop=Decimal("152.00"), targets=[Decimal("162.00")], risk_budget=Decimal("200"), horizon="swing",
        )
        plan = await db.save_engine_plan(draft.model_dump(mode="json"), now=datetime.now(timezone.utc))
        sim.reset_calls()
        metrics["order_preflight_cold_ms"], _ = await _measure_ms(wall_engine.preview(plan["id"], plan["revision"]))
        call_counts["order_preflight_cold"] = dict(sim.calls)
        if hasattr(wall_engine, "prewarm"):
            await wall_engine.prewarm(plan["id"], plan["revision"])
            await asyncio.sleep(0.06)
        sim.reset_calls()
        metrics["order_submit_to_place_ms"], _ = await _measure_ms(
            wall_engine.submit(plan["id"], plan["revision"], "bench-idem-key-0001")
        )
        call_counts["order_submit_to_place"] = dict(sim.calls)
    finally:
        plan_packaging.session_bounds = orig_pkg_bounds
        plan_preflight.session_bounds = orig_pre_bounds

    if hasattr(adapter, "_account_cache"):
        adapter._account_cache.stop()
    if hasattr(adapter, "_quote_pool"):
        adapter._quote_pool.reset()
    adapter2 = TwsBrokerAdapter()
    adapter2._ib, adapter2._state, adapter2._connected_port = sim, "connected", 4002
    adapter2.attach_storage(db)
    svc2 = MarketAssessmentService(TwsDataService(adapter2, db), now=rth_now)
    sim.reset_calls()
    metrics["restart_market_assessment_ms"], _ = await _measure_ms(svc2.get_assessment())
    call_counts["restart_market_assessment"] = dict(sim.calls)
    if hasattr(adapter2, "_account_cache"):
        adapter2._account_cache.stop()
    if hasattr(adapter2, "_quote_pool"):
        adapter2._quote_pool.reset()


async def run_sim() -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        db = DatabaseService(f"{tmp}/bench.db")
        await db.initialize()
        adapter = TwsBrokerAdapter()
        sim = PacedSimIB()
        adapter._ib, adapter._state, adapter._connected_port = sim, "connected", 4002
        adapter.attach_storage(db)
        if hasattr(adapter, "_account_cache"):
            await adapter._account_cache.start("DU123456")
        if hasattr(adapter, "_quote_pool"):
            await adapter._quote_pool.probe_entitlement()
        data = TwsDataService(adapter, db)
        rth_now = lambda: datetime(2026, 12, 4, 15, 30, tzinfo=timezone.utc)
        engine = PlanEngine(db, adapter, now=rth_now)
        metrics: dict[str, float] = {}
        call_counts: dict[str, dict[str, int]] = {}
        await _bench_market_and_setups(sim, data, adapter, rth_now, metrics, call_counts)
        await _bench_live_and_options(sim, db, adapter, data, engine, metrics, call_counts)
        await _bench_orders_and_restart(sim, db, adapter, rth_now, metrics, call_counts)
        await db.close()
        return {"mode": "sim", "meta": _git_meta(), "metrics": metrics, "ibkr_calls": call_counts}

async def run_live(port: int) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        db = DatabaseService(f"{tmp}/bench-live.db")
        await db.initialize()
        adapter = TwsBrokerAdapter()
        adapter.attach_storage(db)
        await adapter.connect("127.0.0.1", port, 1)
        data = TwsDataService(adapter, db)
        engine = PlanEngine(db, adapter)
        metrics: dict[str, float] = {}
        try:
            svc = MarketAssessmentService(data)
            metrics["market_assessment_cold_ms"], _ = await _measure_ms(svc.get_assessment())
            svc._cache.clear()
            metrics["market_assessment_warm_ms"], _ = await _measure_ms(svc.get_assessment())

            spy_cid = await data.get_conid("SPY", "STK")
            aapl_cid = await data.get_conid("AAPL", "STK")
            metrics["quote_cold_ms"], _ = await _measure_ms(adapter.get_quote(aapl_cid))
            metrics["quote_warm_ms"], _ = await _measure_ms(adapter.get_quote(aapl_cid))

            metrics["live_snapshot_ms"], _ = await _measure_ms(
                build_live_snapshot(engine, db, adapter, data, adapter.is_connected)
            )

            opt_svc = OptionService(data)
            exps = await opt_svc.expirations(spy_cid, "SPY")
            if exps:
                strikes = await opt_svc.strikes(spy_cid, exps[0])
                mid_strike = strikes[len(strikes) // 2]
                metrics["option_pair_ms"], _ = await _measure_ms(opt_svc.contract_pair(spy_cid, exps[0], mid_strike))

            draft = PlanDraft(
                conid=aapl_cid, instrument="stock", entry=Decimal("500.00"),
                stop=Decimal("490.00"), targets=[Decimal("520.00")], risk_budget=Decimal("200"),
                horizon="swing",
            )
            plan = await db.save_engine_plan(draft.model_dump(mode="json"), now=datetime.now(timezone.utc))
            metrics["order_preflight_cold_ms"], _ = await _measure_ms(engine.preview(plan["id"], plan["revision"]))
            if hasattr(engine, "prewarm"):
                await engine.prewarm(plan["id"], plan["revision"])
                await asyncio.sleep(0.4)
            metrics["order_preflight_warm_ms"], _ = await _measure_ms(engine.preview(plan["id"], plan["revision"]))
        finally:
            await adapter.disconnect()
            await db.close()
        return {"mode": "live", "port": port, "meta": _git_meta(), "metrics": metrics}


def compare_reports(before_path: str, after_path: str) -> None:
    before = json.loads(Path(before_path).read_text())
    after = json.loads(Path(after_path).read_text())
    print(f"\nOrbit Speed Comparison ({before.get('mode')})")
    print(f"Before: {before['meta']['branch']} @ {before['meta']['commit']}")
    print(f"After:  {after['meta']['branch']} @ {after['meta']['commit']}\n")
    print(f"{'Metric':<34} {'Before (ms)':>12} {'After (ms)':>12} {'Speedup':>10}")
    print("-" * 72)
    keys = list(dict.fromkeys([*before["metrics"].keys(), *after["metrics"].keys()]))
    for key in keys:
        b = before["metrics"].get(key)
        a = after["metrics"].get(key)
        if b is None or a is None:
            continue
        ratio = f"{b / a:.1f}x" if a > 0 else "inf"
        print(f"{key:<34} {b:>12.2f} {a:>12.2f} {ratio:>10}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sim", action="store_true")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--port", type=int, default=4002)
    parser.add_argument("--out", type=str)
    parser.add_argument("--compare", nargs=2, metavar=("BEFORE", "AFTER"))
    args = parser.parse_args()

    if args.compare:
        compare_reports(args.compare[0], args.compare[1])
        return
    report = asyncio.run(run_live(args.port) if args.live else run_sim())
    rendered = json.dumps(report, indent=2)
    if args.out:
        Path(args.out).write_text(rendered)
    print(rendered)


if __name__ == "__main__":
    main()
