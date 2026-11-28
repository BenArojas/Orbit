from datetime import datetime, timedelta, timezone

import httpx
import pytest

from services.ideas_chart import comparison_snapshot
from tests.ideas_fixture import SECRET, fixture_app, fixture_bar


@pytest.mark.parametrize(("now", "is_open"), [
    (datetime(2026, 11, 27, 15, tzinfo=timezone.utc), True),
    (datetime(2026, 11, 28, 15, tzinfo=timezone.utc), False),
])
async def test_strength_uses_one_regular_session_for_all_instruments(now, is_open):
    opened = datetime(2026, 11, 27, 14, 30, tzinfo=timezone.utc)
    closed = opened + timedelta(hours=3, minutes=30)

    class Data:
        async def contract_info(self, conid):
            return {"symbol": "NVDA", "sector_etf": "SMH"}

        async def get_conid(self, symbol, **kwargs):
            return {"SPY": 10, "SMH": 20}[symbol]

        async def history(self, conid, period, timeframe):
            assert timeframe == "15min"
            return {"data": [fixture_bar(at, conid + 100) for at in (
                opened - timedelta(minutes=15), opened, opened + timedelta(minutes=15),
                opened + timedelta(minutes=30), closed,
            )]}

    snapshot = await comparison_snapshot(Data(), 1, "15min", now=now)
    assert snapshot["session"] == {
        "date": "2026-11-27", "open": int(opened.timestamp()),
        "close": int(closed.timestamp()), "is_open": is_open,
    }
    for series in ("stock", "market", "sector"):
        assert len(snapshot[series]["candles"]) == (2 if is_open else 3)
        assert snapshot[series]["candles"][0]["time"] == int(opened.timestamp())


async def test_strength_endpoint_preserves_market_when_sector_is_unmapped(tmp_path):
    app = fixture_app(tmp_path / "strength.db")
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", headers={"X-Orbit-Session": SECRET}) as api:
            response = await api.get("/engine/compare/3/snapshot?timeframe=1w")

    assert response.status_code == 200
    snapshot = response.json()
    assert snapshot["session"] is None
    assert snapshot["stock"]["symbol"] == "NEW"
    assert snapshot["market"]["symbol"] == "SPY"
    assert snapshot["stock"]["candles"] and snapshot["market"]["candles"]
    assert snapshot["sector"] == {
        "conid": None, "symbol": None, "candles": [], "issue": "No verified sector benchmark.",
    }
