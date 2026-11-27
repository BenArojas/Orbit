"""Ideas settings reach actual Python evaluation, with honest chart/Compare coverage."""
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from deps import get_product_data
from exceptions import SymbolNotFoundError

from services import ideas_chart
from tests.ideas_fixture import SECRET, fixture_app


async def test_tune_playbook_and_inspect_charts_and_compare_without_orders(tmp_path):
    path = tmp_path / "ideas.db"
    app = fixture_app(path)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", headers={"X-Orbit-Session": SECRET}) as api:
            pool = (await api.get("/engine/candidates")).json()
            assert {p["symbol"] for p in pool["items"]} == {"NVDA", "MSFT", "NEW"}
            before = (await api.get("/engine/analysis/1")).json()
            rules = {p["id"]: p for p in before["playbooks"]}
            assert rules["lpb"]["match"] is False
            assert rules["bo"]["rules"][0]["pass"] is False
            settings = (await api.get("/engine/playbooks")).json()
            settings["lpb"]["rs"] = 85
            settings["bo"]["postures"].append("selective")
            assert (await api.put("/engine/playbooks", json=settings, headers={"X-Orbit-Session": "wrong"})).status_code == 401
            assert (await api.put("/engine/playbooks", json=settings)).status_code == 200
            after = (await api.get("/engine/analysis/1")).json()
            rules = {p["id"]: p for p in after["playbooks"]}
            assert rules["lpb"]["match"] is True
            assert rules["bo"]["rules"][0]["pass"] is True
            settings["lpb"]["rs"] = 100
            assert (await api.put("/engine/playbooks", json=settings)).status_code == 422
            await assert_chart_indicators(api)
            leading = (await api.get("/engine/compare/1?peers=4")).json()
            lagging = (await api.get("/engine/compare/2")).json()
            assert leading["market"]["periods"]["3M"]["verdict"] == "leading"
            assert lagging["market"]["periods"]["3M"]["verdict"] == "lagging"
            period = leading["market"]["periods"]["3M"]
            assert period["returns"][0]["stock"] == period["returns"][0]["benchmark"] == 0
            assert leading["peers"][0]["periods"]["3M"]["from"] == period["from"]
            assert (await api.get("/engine/compare/3")).json()["sector"]["status"] == "unavailable"
    reopened = fixture_app(path)
    async with reopened.router.lifespan_context(reopened):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=reopened), base_url="http://test", headers={"X-Orbit-Session": SECRET}) as api:
            assert (await api.get("/engine/playbooks")).json()["lpb"]["rs"] == 85


async def test_unresolved_sector_does_not_hide_the_market_comparison(tmp_path, monkeypatch):
    app = fixture_app(tmp_path / "sector.db")
    data = app.dependency_overrides[get_product_data]()
    resolve = data.get_conid

    async def missing_sector(symbol, **kwargs):
        if symbol == "SMH":
            raise SymbolNotFoundError("SMH: missing or ambiguous TWS contract")
        return await resolve(symbol, **kwargs)

    monkeypatch.setattr(data, "get_conid", missing_sector)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", headers={"X-Orbit-Session": SECRET}) as api:
            result = await api.get("/engine/compare/1")
            assert result.status_code == 200
            evidence = result.json()
            assert evidence["market"]["periods"]["3M"]["verdict"] == "leading"
            assert evidence["sector"]["status"] == "unavailable"



async def assert_chart_indicators(api):
    daily = (await api.get("/engine/chart/1")).json()
    weekly = (await api.get("/engine/chart/1?timeframe=1w")).json()
    short = (await api.get("/engine/chart/3")).json()
    assert set(daily["series"]) == set(weekly["series"]) == {"ema_9", "ema_21", "sma_50", "sma_200"}
    assert len(daily["series"]["sma_200"]["points"]) == 101
    assert daily["series"]["ema_9"]["points"][-1]["value"] == pytest.approx(100 - 4 * 20 / 299)
    assert weekly["series"]["ema_9"]["points"][-1]["value"] == pytest.approx(100)
    assert weekly["series"]["ema_9"]["unit"] == "weeks"
    assert short["series"]["sma_200"]["points"] == []
    assert short["series"]["sma_200"]["has_bars"] == 100


async def test_intraday_averages_use_prior_regular_sessions_without_plotting_them(monkeypatch):
    now = datetime(2026, 11, 25, 14, 53, tzinfo=timezone.utc)

    class FixedTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    class Data:
        async def history(self, conid, period, bar):
            if bar != "5min":
                return {"data": []}
            assert period == "7d"
            rows = []
            for day in (20, 23, 24, 25):
                opened = datetime(2026, 11, day, 14, 30, tzinfo=timezone.utc)
                for index in range(-1, 79):
                    stamp = opened + timedelta(minutes=index * 5)
                    price = 100 + len(rows) if 0 <= index < 78 else 100_000
                    rows.append({"t": int(stamp.timestamp() * 1000), "o": price, "h": price,
                                 "l": price, "c": price, "v": 10})
            return {"data": rows}

    monkeypatch.setattr(ideas_chart, "datetime", FixedTime)
    chart = await ideas_chart.chart_evidence(Data(), 1, "5min")
    candles = chart["candles"]
    assert len(candles) == 4
    assert datetime.fromtimestamp(candles[-1]["time"], timezone.utc).minute == 45
    assert all(point["time"] in {bar["time"] for bar in candles} for point in chart["series"]["sma_200"]["points"])
    average = chart["series"]["sma_200"]
    assert average["has_bars"] == 3 * 78 + 4
    assert average["points"][0]["value"] == pytest.approx((sum(range(136, 179)) + sum(range(181, 259)) + sum(range(261, 339)) + 341) / 200)


@pytest.mark.parametrize(("timeframe", "unit", "has_candles"), [
    ("1min", "1-minute bars", False), ("5min", "5-minute bars", False),
    ("15min", "15-minute bars", True), ("30min", "30-minute bars", True),
    ("1h", "hourly bars", True), ("4h", "4-hour bars", True),
    ("1d", "days", True), ("1w", "weeks", True), ("1m", "months", True),
])
async def test_chart_endpoint_supports_each_interval(tmp_path, timeframe, unit, has_candles):
    app = fixture_app(tmp_path / "interval.db")
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test",
                                     headers={"X-Orbit-Session": SECRET}) as api:
            response = await api.get(f"/engine/chart/1?timeframe={timeframe}")
            assert response.status_code == 200
            chart = response.json()
    assert chart["timeframe"] == timeframe
    assert bool(chart["candles"]) is has_candles
    times = {bar["time"] for bar in chart["candles"]}
    for series in chart["series"].values():
        assert series["unit"] == unit
        assert all(point["time"] in times for point in series["points"])
    if timeframe == "1m":
        assert chart["series"]["sma_200"]["has_bars"] >= 200
        assert chart["series"]["sma_200"]["points"][-1]["value"] == pytest.approx(
            sum(bar["close"] for bar in chart["candles"][-200:]) / 200,
        )


def test_shortened_intraday_bar_completes_at_early_close():
    start = datetime(2026, 11, 27, 14, 30, tzinfo=timezone.utc)
    row = {"t": int(start.timestamp() * 1000), "o": 100, "h": 101, "l": 99, "c": 100, "v": 20}
    history = {"data": [row]}
    close = start + timedelta(hours=3, minutes=30)
    assert ideas_chart._intraday_bars(history, close - timedelta(seconds=1), 240) == []
    assert ideas_chart._intraday_bars(history, close, 240)[0]["c"] == 100


def test_monthly_current_bar_completes_after_last_trading_session():
    stamps = [datetime(2026, month, 1, tzinfo=timezone.utc) for month in (10, 11)]
    history = {"data": [{"t": int(at.timestamp() * 1000), "o": 100, "h": 101, "l": 99, "c": 100, "v": 20}
                        for at in stamps]}
    close = datetime(2026, 11, 30, 21, tzinfo=timezone.utc)
    assert len(ideas_chart._monthly_bars(history, close - timedelta(seconds=1))) == 1
    assert len(ideas_chart._monthly_bars(history, close)) == 2
