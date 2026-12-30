"""Integration tests for ThemesService, SQLite persistence, and FastAPI routes."""
from __future__ import annotations

import datetime as dt
import json
from types import SimpleNamespace

import pytest

from domain.agent_theme_tools import execute_theme_tool
from models.themes import (
    CustomThemeCreateRequest,
    CustomThemeUpdateRequest,
    ThemeThresholds,
    TrimEventCreateRequest,
)
from services.agent_mcp_reads import MarketReads
from services.db import DatabaseService
from services.themes_service import ThemesService


def _daily_bars(days: int, start: float, step: float, volume: float = 2_000_000.0) -> list[dict]:
    cur = dt.date(2025, 1, 2)
    out: list[dict] = []
    idx = 0
    while len(out) < days:
        if cur.weekday() < 5:
            c = max(2.0, start + idx * step)
            ts = int(dt.datetime(cur.year, cur.month, cur.day, 21, tzinfo=dt.timezone.utc).timestamp() * 1000)
            out.append({"t": ts, "o": c, "h": c + 1.0, "l": max(1.0, c - 1.0), "c": c, "v": volume})
            idx += 1
        cur += dt.timedelta(days=1)
    return out


async def _seed_stock(db: DatabaseService, conid: int, symbol: str, name: str, bars: list[dict]) -> None:
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    meta = {"conid": conid, "symbol": symbol, "companyName": name, "secType": "STK", "currency": "USD"}
    await db.execute(
        """INSERT INTO contract_metadata_cache
           (conid, symbol, sec_type, currency, primary_exchange, earliest_at, metadata_json, updated_at)
           VALUES (?, ?, 'STK', 'USD', 'NASDAQ', NULL, ?, ?)""",
        (conid, symbol, json.dumps(meta), now),
    )
    await db.upsert_daily_bars(conid, bars)


class _StubIBKR:
    state = SimpleNamespace(authenticated=False)


@pytest.mark.asyncio
async def test_themes_board_detail_holds_and_crud(tmp_path) -> None:
    db = DatabaseService(str(tmp_path / "themes.db"))
    await db.initialize()
    try:
        await _seed_stock(db, 1, "SPY", "SPDR S&P 500", _daily_bars(150, 500.0, 0.1))
        await _seed_stock(db, 2, "CIBR", "First Trust Cyber", _daily_bars(150, 60.0, 0.35))
        await _seed_stock(db, 3, "CRWD", "CrowdStrike", _daily_bars(150, 280.0, 0.6))
        await _seed_stock(db, 4, "PANW", "Palo Alto", _daily_bars(150, 150.0, 0.5))
        await _seed_stock(db, 5, "IBB", "iShares Biotech", _daily_bars(150, 80.0, 0.25))
        await _seed_stock(db, 6, "XHB", "SPDR Homebuilders", _daily_bars(150, 120.0, -0.2))
        await _seed_stock(db, 7, "DHI", "DR Horton", _daily_bars(150, 160.0, -0.25))

        await db.record_broker_positions(
            "acct-1", "DU12345", "2026-01-01T00:00:00Z",
            [
                {"symbol": "CRWD", "conid": 3, "secType": "STK", "position": 20, "avgCost": 310.0},
                {"symbol": "DHI", "conid": 7, "secType": "STK", "position": 15, "avgCost": 155.0},
            ],
        )

        rs_stub = SimpleNamespace(_records=[
            {"symbol": "COHR", "sector": "Optical", "published_percentile": 96},
            {"symbol": "LITE", "sector": "Optical", "published_percentile": 93},
            {"symbol": "CIEN", "sector": "Optical", "published_percentile": 90},
        ])
        svc = ThemesService(_StubIBKR(), db, rs_stub)

        board = await svc.get_board()
        assert board.themes[0].id == "cybersecurity"
        assert board.themes[0].weeks_leading >= 1
        assert len(board.emerging_clusters) == 1
        assert board.emerging_clusters[0].label == "Optical"

        detail = await svc.get_theme_detail("cybersecurity")
        assert detail is not None
        assert len(detail.stocks) == 2
        assert detail.stocks[0].symbol in {"CRWD", "PANW"}

        # Record two partial-fill executions for the same sell order_id -> counts as 1 real trim
        await db.record_broker_execution("exec-1", {
            "symbol": "CRWD", "conid": 3, "sec_type": "STK", "side": "SLD",
            "order_id": 777, "quantity": "3", "price": "370.0",
        })
        await db.record_broker_execution("exec-2", {
            "symbol": "CRWD", "conid": 3, "sec_type": "STK", "side": "SLD",
            "order_id": 777, "quantity": "3", "price": "370.2",
        })

        holds = await svc.get_holds()
        by_sym = {h.symbol: h for h in holds.items}
        assert "CRWD" in by_sym and by_sym["CRWD"].trims_logged == 1
        assert "DHI" in by_sym and by_sym["DHI"].action_signal == "theme_exit"

        created = await svc.create_custom_theme(CustomThemeCreateRequest(
            name="Optical Basket", symbols=["CRWD", "PANW"]
        ))
        assert created.id.startswith("custom_optical_basket_")
        updated = await svc.update_custom_theme(created.id, CustomThemeUpdateRequest(
            name="Optical Basket v2", symbols=["CRWD"]
        ))
        assert updated is not None and updated.name == "Optical Basket v2"
        assert await svc.delete_custom_theme(created.id) is True

        saved = await svc.save_thresholds(ThemeThresholds(
            entry_max_atr=2.4, trim_min_atr=5.5, breadth_floor_pct=40.0,
            min_price_usd=10.0, min_avg_dollar_vol=20_000_000.0,
        ))
        assert saved.entry_max_atr == 2.4

        reads = MarketReads(_StubIBKR(), _StubIBKR(), db=db, themes=svc)
        mcp_board = await execute_theme_tool(reads, "themes_board", "{}")
        assert mcp_board["status"] == "available"
        assert mcp_board["themes"][0]["id"] == "cybersecurity"
        mcp_detail = await execute_theme_tool(reads, "theme_detail", '{"theme_id":"cybersecurity"}')
        assert mcp_detail["status"] == "available"
        assert "sparkline" not in mcp_detail["stocks"][0]
        mcp_holds = await execute_theme_tool(reads, "theme_holds", "{}")
        assert mcp_holds["status"] == "available"
        assert len(mcp_holds["items"]) == 2
        assert (await execute_theme_tool(reads, "theme_detail", '{"theme_id":"../bad"}'))["status"] == "unavailable"
    finally:
        await db.close()
