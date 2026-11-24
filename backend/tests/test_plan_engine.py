"""Authenticated Phase 2 workflow: exact money, immutable state, and fail-closed previews."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import httpx
import pytest
from fastapi import FastAPI

from models.tws_execution_assistant import QuoteSnapshot
from routers.plan_engine import router, engine
from services.db import DatabaseService
from services.plan_engine import PlanEngine
from services.tws_broker_adapter import TwsPlaceOrderGuardError
from sidecar_security import SidecarSecurityMiddleware

NOW = datetime(2026, 11, 13, 15, 0, tzinfo=timezone.utc)
DRAFT = {"conid": 1, "entry": "18.90", "trigger": "18.85", "stop": "18.05", "targets": ["20.00"], "risk_budget": "500"}


class Broker:
    def __init__(self):
        self.quote = QuoteSnapshot(bid=18.88, ask=18.89, received_at=NOW, market_data_type="live")
        self.metadata = {"secType": "STK", "currency": "USD", "min_tick": .01}
        self.power = "100000"
        self.positions = []

    def assert_paper_identity(self):
        return "DU123456"

    async def contract_metadata(self, conid):
        return self.metadata

    async def entry_account_snapshot(self):
        return {"summary": {"BuyingPower": {"value": self.power, "currency": "USD"}}, "summary_freshness": "fresh", "received_at": NOW.isoformat()}

    async def get_quote(self, *args, **kwargs):
        return self.quote

    async def flush_storage(self):
        pass

    def get_reconciliation(self):
        return NS(positions=self.positions)


def client(service):
    app = FastAPI()
    app.include_router(router)
    app.add_middleware(SidecarSecurityMiddleware, secret="a" * 64)
    app.dependency_overrides[engine] = lambda: service
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", headers={"X-Orbit-Session": "a" * 64})


async def test_plan_revision_reconciliation_and_guardrails_survive_restart(tmp_path):
    path = str(tmp_path / "engine.db")
    db = DatabaseService(path)
    await db.initialize()
    broker = Broker()
    service = PlanEngine(db, broker, now=lambda: NOW)
    async with client(service) as api:
        denied = await api.post("/engine/plans", json=DRAFT, headers={"X-Orbit-Session": "wrong"})
        assert denied.status_code == 401
        created = (await api.post("/engine/plans", json=DRAFT)).json()
        pid = created["id"]
        preview = (await api.post(f"/engine/plans/{pid}/preview", json={"revision": 1})).json()
        assert preview["eligible"] is True, preview
        assert preview["sizing"]["quantity"] == 588
        assert preview["sizing"]["planned_risk"] == "499.80"
        assert preview["capabilities"]["order_submission"] is True
        assert preview["capabilities"]["paper_only"] is True
        assert preview["capabilities"]["option_brackets"] is False
        assert preview["legs"][0]["order_type"] == "STP LMT"
        assert preview["legs"][0]["limit"] == "18.90"
        assert preview["legs"][-1]["tif"] == "GTC"
        revised = await api.post(f"/engine/plans/{pid}/revisions", json={"based_on": 1, "accept": True, "draft": DRAFT})
        assert revised.json()["revision"] == 2
        assert (await api.post(f"/engine/plans/{pid}/revisions", json={"based_on": 2, "accept": True, "draft": {**DRAFT, "conid": 2}})).status_code == 409
        assert (await api.post(f"/engine/plans/{pid}/preview", json={"revision": 1})).status_code == 409
        assert (await api.post(f"/engine/plans/{pid}/revisions", json={"based_on": 1, "accept": True, "draft": DRAFT})).status_code == 409
        preview = (await api.post(f"/engine/plans/{pid}/preview", json={"revision": 2})).json()
        legs = preview["legs"]
        for eid, leg, side, price in (("buy", legs[0], "BOT", "18.90"), ("stop", legs[-1], "SLD", "18.05")):
            payload = {"execution_id": eid, "order_ref": leg["order_ref"], "conid": 1, "quantity": "588", "price": price,
                       "side": side, "account": "DU123456", "currency": "USD", "executed_at": (NOW - timedelta(minutes=2)).isoformat()}
            await db.record_broker_execution(eid, payload)
            await db.record_broker_execution(eid, payload)
            await db.record_broker_commission(eid, {"amount": "1", "currency": "USD"})
            await db.record_broker_commission(eid, {"amount": "1", "currency": "USD"})
        state = (await api.get("/engine/state")).json()
        assert state["realized_loss_today"] == "501.80"
        assert state["trades"][0]["open_quantity"] == "0"
        assert state["trades"][0]["net_realized"] == "-501.80"
        assert state["cooldown_until"] == (NOW + timedelta(minutes=13)).isoformat()
        assert len(await db.fetch_all("SELECT * FROM engine_events")) == 2
        assert (await api.post(f"/engine/plans/{pid}/revisions", json={"based_on": 2, "accept": True, "draft": DRAFT})).status_code == 409
        assert (await api.put("/engine/guardrails", json={"daily_loss_limit": "500"})).status_code == 200
    await db.close()
    reopened = DatabaseService(path)
    await reopened.initialize()
    service = PlanEngine(reopened, broker, now=lambda: NOW)
    async with client(service) as api:
        stored = (await api.get(f"/engine/plans/{pid}")).json()
        assert [r["revision"] for r in stored["revisions"]] == [1, 2]
        new = (await api.post("/engine/plans", json=DRAFT)).json()
        blocked = (await api.post(f"/engine/plans/{new['id']}/preview", json={"revision": 1})).json()
        assert {"daily_loss", "cooldown"} <= set(blocked["blocks"])
        assert (await api.get("/engine/state")).json()["realized_loss_today"] == "501.80"
        assert len(await reopened.fetch_all("SELECT * FROM engine_events")) == 2
    await reopened.close()


@pytest.mark.parametrize("failure,expected", [
    ("frozen", "quote_not_eligible"), ("stale", "quote_not_eligible"), ("future", "quote_not_eligible"),
    ("spread", "spread"), ("chase", "chase_limit"), ("power", "buying_power"),
    ("held", "existing_position_no_averaging"), ("holiday", "outside_regular_hours"),
])
async def test_public_preview_refuses_unsafe_inputs(tmp_path, failure, expected):
    db = DatabaseService(str(tmp_path / "test.db"))
    await db.initialize()
    broker = Broker()
    now = NOW
    if failure == "frozen": broker.quote.market_data_type = "frozen"
    if failure == "stale": broker.quote.received_at = NOW - timedelta(seconds=6)
    if failure == "future": broker.quote.received_at = NOW + timedelta(seconds=1)
    if failure == "spread": broker.quote.bid = 18.5
    if failure == "chase": broker.quote.ask = 18.91
    if failure == "power": broker.power = "10"
    if failure == "held": broker.positions = [NS(conid=1, position=1)]
    if failure == "holiday": now = datetime(2026, 12, 25, 15, tzinfo=timezone.utc)
    async with client(PlanEngine(db, broker, now=lambda: now)) as api:
        pid = (await api.post("/engine/plans", json=DRAFT)).json()["id"]
        response = await api.post(f"/engine/plans/{pid}/preview", json={"revision": 1})
        assert response.status_code == 200, response.text
        assert response.json()["eligible"] is False
        assert expected in response.json()["blocks"]
    await db.close()


async def test_options_premium_risk_and_small_budget_have_no_brackets(tmp_path):
    db = DatabaseService(str(tmp_path / "options.db"))
    await db.initialize()
    broker = Broker()
    broker.metadata = {"secType": "OPT", "currency": "USD", "min_tick": .01, "multiplier": "100", "right": "C", "expiry": "20261218"}
    broker.quote.bid, broker.quote.ask = 2.48, 2.50
    async with client(PlanEngine(db, broker, now=lambda: NOW)) as api:
        for budget, quantity in (("500", 2), ("100", 0)):
            draft = {"conid": 2, "instrument": "option", "entry": "2.50", "risk_budget": budget}
            sized = await api.post("/engine/size", json=draft)
            assert sized.status_code == 200
            assert sized.json()["sizing"]["quantity"] == quantity
            assert sized.json()["order_submission"] is False
            assert sized.json()["expiry"] == "20261218"
            pid = (await api.post("/engine/plans", json=draft)).json()["id"]
            result = (await api.post(f"/engine/plans/{pid}/preview", json={"revision": 1})).json()
            assert result["sizing"]["quantity"] == quantity
            assert len(result["legs"]) == (1 if quantity else 0)
            assert all(leg["action"] == "BUY" for leg in result["legs"])
        draft["stop"] = "1.00"
        assert (await api.post("/engine/plans", json=draft)).status_code == 422
        assert (await api.post("/engine/size", json=draft)).status_code == 422
        draft.pop("stop")
        broker.metadata["multiplier"] = "10"
        assert (await api.post("/engine/size", json=draft)).status_code == 422
    await db.close()


async def test_unknown_commission_account_binding_and_paper_failure_are_visible(tmp_path):
    db = DatabaseService(str(tmp_path / "boundary.db"))
    await db.initialize()
    broker = Broker()
    service = PlanEngine(db, broker, now=lambda: NOW)
    async with client(service) as api:
        pid = (await api.post("/engine/plans", json=DRAFT)).json()["id"]
        preview = (await api.post(f"/engine/plans/{pid}/preview", json={"revision": 1})).json()
        leg = preview["legs"][0]
        fill = {"execution_id": "entry", "order_ref": leg["order_ref"], "conid": 1,
                "account": "DU123456", "quantity": "1", "price": "18.90", "side": "BOT",
                "currency": "USD", "executed_at": NOW.isoformat()}
        await db.record_broker_execution("entry", fill)
        assert (await api.get("/engine/state")).json()["incomplete"] is True
        await db.record_broker_commission("entry", {"amount": "1", "currency": "USD"})
        assert (await api.get("/engine/state")).json()["incomplete"] is False
        await db.record_broker_execution("external", {**fill, "execution_id": "external", "order_ref": "unmatched"})
        state = (await api.get("/engine/state")).json()
        assert state["unmatched_execution_count"] == 1 and state["incomplete"] is True
        other = (await api.post("/engine/plans", json=DRAFT)).json()["id"]
        await api.post(f"/engine/plans/{other}/preview", json={"revision": 1})
        broker.assert_paper_identity = lambda: "DU999999"
        assert (await api.post(f"/engine/plans/{other}/preview", json={"revision": 1})).status_code == 409
        def reject():
            raise TwsPlaceOrderGuardError("not_paper_account")
        broker.assert_paper_identity = reject
        response = await api.post(f"/engine/plans/{other}/preview", json={"revision": 1})
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "not_paper_account"
        broker.assert_paper_identity = lambda: "DU123456"
        async def unavailable(*args, **kwargs):
            raise TimeoutError("fixture timeout")
        broker.contract_metadata = unavailable
        assert (await api.post("/engine/size", json=DRAFT)).status_code == 503
        response = await api.post(f"/engine/plans/{other}/preview", json={"revision": 1})
        assert response.status_code == 503
        assert "nothing was sent" in response.json()["detail"]["message"]
    await db.close()


@pytest.mark.parametrize("fresh_event", [False, True])
async def test_preview_requires_observed_buying_power_not_cached_summary(tmp_path, fresh_event):
    import asyncio
    from eventkit import Event
    from services.tws_broker_adapter import TwsBrokerAdapter
    db = DatabaseService(str(tmp_path / "margin.db"))
    await db.initialize()
    broker = Broker()
    broker._entry_account_lock = asyncio.Lock()
    broker._await_data = lambda future: future
    events, cancelled = Event(), []
    future = asyncio.get_running_loop().create_future()
    def request(*args):
        if fresh_event:
            events.emit(NS(account="DU123456", tag="BuyingPower", value="100000", currency="USD"))
        future.set_result(None)
    broker._ib = NS(accountSummaryEvent=events,
                    wrapper=NS(startReq=lambda rid: future, _endReq=lambda rid: None),
                    client=NS(getReqId=lambda: 7, reqAccountSummary=request,
                              cancelAccountSummary=lambda rid: cancelled.append(rid)))
    broker.entry_account_snapshot = lambda: TwsBrokerAdapter.entry_account_snapshot(broker)
    current = datetime.now(timezone.utc)
    broker.quote.received_at = current
    async with client(PlanEngine(db, broker, now=lambda: datetime.now(timezone.utc))) as api:
        pid = (await api.post("/engine/plans", json=DRAFT)).json()["id"]
        response = await api.post(f"/engine/plans/{pid}/preview", json={"revision": 1})
        assert response.status_code == 200, response.text
        blocks = response.json()["blocks"]
        assert any(b.startswith("buying_power") for b in blocks) is not fresh_event
        assert cancelled == [7]
    await db.close()


async def test_intraday_package_expires_before_early_close_without_expiring_protection(tmp_path):
    db = DatabaseService(str(tmp_path / "early-close.db"))
    await db.initialize()
    now = datetime(2026, 11, 27, 17, 50, tzinfo=timezone.utc)
    async with client(PlanEngine(db, Broker(), now=lambda: now)) as api:
        pid = (await api.post("/engine/plans", json={**DRAFT, "horizon": "intraday"})).json()["id"]
        response = await api.post(f"/engine/plans/{pid}/preview", json={"revision": 1})
        assert response.status_code == 200, response.text
        legs = response.json()["legs"]
        assert legs[0]["tif"] == "GTD"
        assert legs[0]["expires_at"] == "2026-11-27T17:55:00+00:00"
        assert legs[-1]["time_condition"] == "20261127 12:55:00 US/Eastern"
        assert all(leg["tif"] == "GTC" for leg in legs[1:])
        assert not any("oca_group" in leg for leg in legs)
        assert legs[-1]["transmit"] and all(not leg["transmit"] for leg in legs[:-1])
    await db.close()
