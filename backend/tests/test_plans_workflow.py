"""Shared-risk acceptance is atomic; watched prices are read-only and honest."""
from datetime import timedelta

from tests.test_plan_engine import Broker, DRAFT, NOW, client
from services.db import DatabaseService
from services.plan_engine import PlanEngine


async def test_shared_risk_and_watch_prices_preserve_revisions_and_fail_closed(tmp_path):
    db = DatabaseService(str(tmp_path / "plans.db"))
    await db.initialize()
    broker = Broker()
    service = PlanEngine(db, broker, now=lambda: NOW)
    try:
        async with client(service) as api:
            first = (await api.post("/engine/plans", json={**DRAFT, "watching": True})).json()
            second = (await api.post("/engine/plans", json={**DRAFT, "horizon": "intraday"})).json()
            selections = [{"plan_id": plan["id"], "revision": 1} for plan in (first, second)]
            request = {"plans": selections, "risk_budget": "250"}
            assert (await api.post("/engine/risk-preview", json={**request, "plans": selections * 2})).status_code == 422
            assert (await api.post("/engine/risk-preview", json={**request, "plans": [selections[0]] * 2})).status_code == 422
            proposal = await api.post("/engine/risk-preview", json=request)
            assert proposal.status_code == 200, proposal.text
            assert [item["sizing"]["quantity"] for item in proposal.json()["items"]] == [294, 294]
            assert [item["sizing"]["planned_risk"] for item in proposal.json()["items"]] == ["249.90", "249.90"]
            assert (await api.post("/engine/risk-revisions", json=request)).status_code == 422
            assert (await api.get(f"/engine/plans/{first['id']}")).json()["revision"] == 1
            accepted = await api.post("/engine/risk-revisions", json={**request, "accept": True})
            assert accepted.status_code == 200, accepted.text
            assert [item["revision"] for item in accepted.json()["items"]] == [2, 2]
            assert accepted.json()["items"][0]["draft"]["watching"] is True
            assert (await api.post("/engine/risk-revisions", json={**request, "accept": True})).status_code == 409

            # A concurrent edit after metadata reads must roll back even the
            # first staged revision when a later plan conflicts in the DB.
            original_save, original_proposal = db.save_engine_plans_atomic, service.risk_proposal
            async def race(proposal_request):
                result = await original_proposal(proposal_request)
                await original_save([(second["id"], 2, result["items"][1]["plan"]["draft"])])
                return result
            service.risk_proposal = race
            latest = {"plans": [{"plan_id": p["id"], "revision": 2} for p in (first, second)], "risk_budget": "300", "accept": True}
            assert (await api.post("/engine/risk-revisions", json=latest)).status_code == 409
            stored = (await api.get(f"/engine/plans/{first['id']}")).json()
            assert stored["revision"] == 2 and len(stored["revisions"]) == 2
            assert stored["draft"]["risk_budget"] == "250"
            service.risk_proposal = original_proposal

            path = f"/engine/plans/{first['id']}/watch-status"
            watch = (await api.get(path)).json()
            assert watch["status"] == "at_entry" and watch["distance"] == "-0.04"
            assert watch["order_submission"] is False
            broker.quote.bid, broker.quote.ask = 18.81, 18.82
            assert (await api.get(path)).json()["status"] == "near"
            broker.quote.bid, broker.quote.ask = 18.71, 18.72
            assert (await api.get(path)).json()["status"] == "waiting"
            broker.quote.bid, broker.quote.ask = 18.90, 18.91
            assert (await api.get(path)).json()["status"] == "past_limit"
            for field, value in (("market_data_type", "frozen"), ("market_data_type", "unknown"),
                                 ("received_at", NOW - timedelta(seconds=6))):
                broker.quote.market_data_type, broker.quote.received_at = "live", NOW
                setattr(broker.quote, field, value)
                result = (await api.get(path)).json()
                assert result["status"] == "unavailable" and result["distance"] is None
            broker.quote.market_data_type, broker.quote.received_at = "delayed", NOW
            assert (await api.get(path)).json()["market_data_type"] == "delayed"
            assert (await api.get(f"/engine/plans/{second['id']}/watch-status")).status_code == 409
            async def unavailable(*args, **kwargs):
                raise TimeoutError()
            broker.get_quote = unavailable
            assert (await api.get(path)).status_code == 503
            assert await db.engine_order_refs() == []
    finally:
        await db.close()
