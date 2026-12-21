"""Temporary SQLite and deterministic fake TWS reads for the Ideas public workflow."""
import json
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import exchange_calendars as xcals
from fastapi import FastAPI

from deps import get_db, get_product_data, get_rs_leaders, get_market_assessment, get_tws_adapter
from models.market_assessment import MarketAssessmentResponse
from models.rs import RSItem, RSLeadersResponse
from models.tws_execution_assistant import QuoteSnapshot
from services.discovery_evidence import DiscoveryEvidenceService
from services.tws_market_scanner import TwsMarketScanner
from routers import market_scanner, chart_plan_drafts, drawings, plan_engine, triggers, watchlist
from services.db import DatabaseService
from services.tws_data import TwsDataService
from sidecar_security import SidecarSecurityMiddleware

SECRET = "ideas-fixture-session-only"


def fixture_bar(stamp, close):
    return {"t": int(stamp.timestamp() * 1000), "o": close, "h": close + .01,
            "l": close - .01, "c": close, "v": 1000}


def fixture_months(now):
    month_index = now.year * 12 + now.month - 1
    for index in range(240):
        year, month = divmod(month_index - 239 + index, 12)
        yield fixture_bar(datetime(year, month + 1, 1, tzinfo=timezone.utc), 70 + index / 2)


def fixture_intraday(exchange, sessions, bar):
    minutes = {"1min": 1, "15min": 15, "30min": 30, "1h": 60, "4h": 240}[bar]
    step = timedelta(minutes=minutes)
    rows = []
    for day in sessions[-8:]:
        stamp, close = exchange.session_open(day), exchange.session_close(day)
        while stamp < close:
            rows.append(fixture_bar(stamp, 80 + len(rows) / 100))
            stamp += step
    return rows


class FixtureData:
    def __init__(self, db):
        self.db = db
        self.adapter = NS(get_quote=self.quote)
        self._connection_id = "fixture-session"
        self.is_connected = lambda: True
        row = NS(rank=0, contractDetails=NS(contract=NS(conId=1, symbol="NVDA"), longName="Nvidia"))
        self._ib = NS(reqScannerSubscription=lambda *args, **kwargs: [row], cancelScannerSubscription=lambda _: None)
        self._market_scanner = TwsMarketScanner(self)
        self._discovery_evidence = DiscoveryEvidenceService(self)
        self.local = TwsDataService(self.adapter, db)
        self.now = datetime.now(timezone.utc)

    async def quote(self, conid):
        return QuoteSnapshot(bid=100, ask=100.01, received_at=datetime.now(timezone.utc), market_data_type="live")

    async def get_conid(self, symbol, **kwargs):
        from exceptions import SymbolNotFoundError
        ids = {"NVDA": 1, "MSFT": 2, "NEW": 3, "AMD": 4, "SPY": 10, "SMH": 20}
        if symbol not in ids:
            raise SymbolNotFoundError(symbol)
        return ids[symbol]

    async def contract_info(self, conid):
        return {"conid": conid, "symbol": {1: "NVDA", 2: "MSFT", 3: "NEW", 4: "AMD", 10: "SPY", 20: "SMH"}[conid],
                "sector_etf": None if conid == 3 else "SMH", "sector_etf_source": "ibkr", "companyHeader": "Fixture stock"}

    async def contract_metadata(self, conid):
        return {**await self.contract_info(conid), "secType": "STK", "currency": "USD", "min_tick": "0.01"}

    async def watch_chart_bars(self, _conid, *, duration, bar_size):
        yield []

    async def history(self, conid, period, bar):
        exchange = xcals.get_calendar("XNYS")
        sessions = exchange.sessions_in_range(self.now.date() - timedelta(days=800), self.now.date() - timedelta(days=1))
        if bar == "1m":
            rows = list(fixture_months(self.now))
        elif bar in ("1min", "15min", "30min", "1h", "4h"):
            rows = fixture_intraday(exchange, sessions, bar)
        elif bar == "5min":
            return {"data": [], "coverage": {"ath_status": "unknown"}}
        else:
            if bar == "1w":
                current_week = self.now.date().isocalendar()[:2]
                closed_weeks = [d for wk, d in {d.isocalendar()[:2]: d for d in sessions}.items() if wk < current_week]
                days = closed_weeks[-(20 if conid == 3 else 70):]
            else:
                days = sessions[-(100 if conid == 3 else 300):]
            rows = []
            for index, day in enumerate(days):
                close = 100 if bar == "1w" or conid in (10, 20) else 80 + index * 20 / (len(days) - 1) if conid != 2 else 120 - index / 10
                rows.append(fixture_bar(day, close))
        return {"data": rows, "source": "tws", "coverage": {"ath_status": "partial", "reason": "Fixture history does not reach listing."}}

    async def get_watchlists(self):
        return await self.db.local_watchlists()

    async def create_watchlist(self, name):
        return await self.local.create_watchlist(name)

    async def delete_watchlist(self, wid):
        return await self.db.delete_local_watchlist(wid)

    async def add_to_watchlist(self, wid, name, conid):
        metadata = await self.contract_info(conid)
        await self.db.upsert_instrument(conid, metadata["symbol"])
        return await self.db.edit_local_watchlist(wid, conid)

    async def remove_from_watchlist(self, wid, name, conid):
        return await self.db.edit_local_watchlist(wid, conid, remove=True)


class FixtureMarket:
    async def get_assessment(self):
        return MarketAssessmentResponse(status="partial", posture="selective", expected_session="2026-11-13", evidence_session="2026-11-13",
            calculated_at=datetime.now(timezone.utc).isoformat(),
            indices=[{"symbol": "SPY", "close": 100, "trend": "constructive"}, {"symbol": "QQQ", "close": 100, "trend": "constructive"}, {"symbol": "IWM", "close": 98, "trend": "weak"}],
            sectors=[], participation={"total": 11, "available": 10, "missing": 1, "confirmed_above": 6, "possible_above_min": 6, "possible_above_max": 7},
            issues=["One sector unavailable in this fixture."])


def fixture_app(path, *, gateway=False):
    db = DatabaseService(str(path))
    adapter = None
    if gateway:
        import shutil
        from routers.product_data import account_status
        from services.tws_broker_adapter import TwsBrokerAdapter
        from services.market_assessment import MarketAssessmentService
        from services.rs_leaders import RSLeadersService
        from services.instrument_identity import InstrumentIdentityService
        adapter = TwsBrokerAdapter()
        data = TwsDataService(adapter, db)
        market_service = MarketAssessmentService(data)
        cache = Path(path).parent / "rs.json"
        saved = Path.home() / ".parallax" / "rs_snapshot_v2.json"
        if saved.exists():
            shutil.copyfile(saved, cache)
        rs = RSLeadersService(data, InstrumentIdentityService(db), cache_path=cache)
    else:
        data = FixtureData(db)
        market_service = FixtureMarket()
    snapshot = RSLeadersResponse(status="available", freshness="unknown", source_revision="fixture-revision", items=[
        RSItem(conid=1, symbol="NVDA", company_name="Fixture Nvidia", published_percentile=88, source_rank=1)])
    if not gateway:
        rs = NS(get_snapshot=lambda: snapshot)

    @asynccontextmanager
    async def lifespan(app):
        await db.initialize()
        try:
            if adapter:
                adapter.attach_storage(db)
                await adapter.connect("127.0.0.1", 4002, 1)
                adapter.assert_paper_identity()
            if not gateway and not await db.local_watchlists():
                await db.create_local_watchlist_with_rows("Growth", [{"conid": 1, "symbol": "NVDA"}, {"conid": 2, "symbol": "MSFT"}, {"conid": 3, "symbol": "NEW"}])
            yield
        finally:
            if adapter:
                await adapter.flush_storage()
                await adapter.disconnect()
            await db.close()

    app = FastAPI(lifespan=lifespan)
    for router in (market_scanner.router, plan_engine.router, chart_plan_drafts.router, drawings.router, triggers.router, watchlist.router):
        app.include_router(router)
    if gateway:
        app.add_api_route("/data/account/status", account_status, methods=["GET"])
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_tws_adapter] = lambda: adapter if gateway else data
    app.dependency_overrides[get_product_data] = lambda: data
    app.dependency_overrides[get_rs_leaders] = lambda: rs
    app.dependency_overrides[get_market_assessment] = lambda: market_service
    app.dependency_overrides[plan_engine.engine] = lambda: NS(db=db)

    @app.get("/session/status")
    async def session_status():
        return {"authenticated": True}

    @app.get("/broker/status")
    async def broker_status():
        fixture_adapter = getattr(app.state, "tws_adapter", None)
        if fixture_adapter is not None:
            return fixture_adapter.get_status(True)
        if adapter:
            return adapter.get_status(await adapter.check_api_server())
        return {"connected": True, "connection_id": data._connection_id, "adapter_state": "connected", "connected_port": 4002,
                "api_server_available": True, "kill_switch_active": False,
                "reconciliation_summary": {"position_count": 0, "open_order_count": 0, "unmanaged_order_count": 0}}

    @app.get("/sectors/rotation-strip")
    async def sector_strip():
        return []

    @app.get("/market/assessment")
    async def market():
        return await market_service.get_assessment()

    @app.get("/market/conid/{symbol}")
    async def conid(symbol: str, sec_type: str = "STK"):
        cid = await data.get_conid(symbol, sec_type=sec_type)
        return {"conid": cid, "symbol": symbol}

    @app.get("/settings")
    async def settings():
        return {"theme_mode": await db.get_setting("theme_mode") or "light"}

    @app.put("/settings/theme_mode")
    async def theme(body: dict):
        await db.set_setting("theme_mode", body["value"])
        return body

    app.add_middleware(SidecarSecurityMiddleware, secret=SECRET)
    return app


if __name__ == "__main__":
    import uvicorn
    import socket
    import logging
    logging.getLogger("ib_async").setLevel(logging.CRITICAL)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    print(json.dumps({"port": sock.getsockname()[1]}), flush=True)
    uvicorn.run(fixture_app(sys.argv[1], gateway="--gateway" in sys.argv), log_level="error", access_log=False, loop="asyncio", fd=sock.fileno())
