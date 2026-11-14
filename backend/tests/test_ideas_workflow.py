"""Ideas settings reach actual Python evaluation, with honest chart/Compare coverage."""
import httpx
import pytest
from deps import get_product_data
from exceptions import SymbolNotFoundError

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
            chart = (await api.get("/engine/chart/1")).json()
            short = (await api.get("/engine/chart/3")).json()
            assert len(chart["series"]["sma_200"]["points"]) == 101
            assert chart["series"]["weekly_ema_9"]["points"][-1]["value"] == pytest.approx(100)
            assert chart["series"]["weekly_ema_9"]["points"][0]["time"] >= chart["candles"][0]["time"]
            assert short["series"]["sma_200"]["points"] == []
            assert short["series"]["sma_200"]["has_bars"] == 100
            assert short["series"]["weekly_ema_9"]["points"] == []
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
