"""Tests for Scenario Trees (Primary Breakdown Put -> Ready Bounce Call Sub-Plan)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from models.scenarios import ScenarioBranchCreate, ScenarioTreeCreate
from models.tws_execution_assistant import QuoteSnapshot
from services.db import DatabaseService
from services.plan_engine import PlanEngine
from services.scenario_trees import ScenarioTreeService


async def _stock_scenario(db):
    await db.initialize()
    adapter = _scenario_adapter({"price": 97.0})
    adapter.contract_metadata.side_effect = lambda cid: {"conid": cid, "symbol": "TEST"}
    adapter.get_quote.side_effect = None
    adapter.get_quote.return_value = QuoteSnapshot(last=97, market_data_type="live", received_at=NOW)
    service = ScenarioTreeService(PlanEngine(db, adapter, now=lambda: NOW))
    plans = [await db.save_engine_plan({
        "instrument": "stock", "conid": cid, "entry": price, "stop": "90", "targets": ["110"],
        "risk_budget": "100", "horizon": "swing", "watching": True,
    }, now=NOW) for cid, price in [(101, "104"), (101, "96"), (101, "99"), (102, "96")]]
    branch = ScenarioBranchCreate(plan_id=plans[1]["id"], label="Retest", trigger_condition="below", trigger_price="96")
    req = ScenarioTreeCreate(name="Two paths", primary_plan_id=plans[0]["id"], underlying_conid=101,
                             underlying_symbol="TEST", branches=[branch])
    return service, req, plans


@pytest.mark.asyncio
async def test_stock_scenario_survives_restart_and_tracks_latest_revision(tmp_path):
    path = str(tmp_path / "restart.db")
    db = DatabaseService(path)
    try:
        svc, req, plans = await _stock_scenario(db)
        tree = await svc.create(req)
        assert (await svc.status(tree["id"])).nodes[1].surface_state == "watching"
        adapter = svc.engine.adapter
    finally:
        await db.close()
    db = DatabaseService(path)
    await db.initialize()
    try:
        svc = ScenarioTreeService(PlanEngine(db, adapter, now=lambda: NOW))
        assert (await svc.list_trees())[0]["id"] == tree["id"]
        plan = plans[1]
        await db.save_engine_plan({**plan["draft"], "risk_budget": "80"}, plan_id=plan["id"], based_on=1, now=NOW)
        adapter.get_quote.return_value = QuoteSnapshot(last=96, market_data_type="live", received_at=NOW)
        status = await svc.status(tree["id"])
        assert status.nodes[1].surface_state == "ready_for_confirmation" and status.nodes[1].plan_revision == 2
        assert not status.order_submission and not await db.engine_order_refs()
        await svc.delete_tree(tree["id"])
        assert len(await db.engine_plans()) == 4
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_scenario_rejects_inconsistent_links_and_duplicate_appends(tmp_path):
    db = DatabaseService(str(tmp_path / "links.db"))
    try:
        svc, req, plans = await _stock_scenario(db)
        branch = req.branches[0]
        for changes in ({"plan_id": plans[0]["id"]}, {"plan_id": plans[3]["id"]},
                        {"label": " "}, {"trigger_condition": None}, {"branch_kind": "primary"}):
            with pytest.raises(ValueError):
                await svc.create(req.model_copy(update={"branches": [branch.model_copy(update=changes)]}))
        assert not await svc.list_trees()
        tree = await svc.create(req)
        with pytest.raises(ValueError):
            await svc.add_branch(tree["id"], branch.model_copy(update={"plan_id": plans[3]["id"]}))
        add = branch.model_copy(update={"plan_id": plans[2]["id"]})
        results = await asyncio.gather(*(svc.add_branch(tree["id"], add) for _ in range(2)), return_exceptions=True)
        assert sum(isinstance(r, ValueError) for r in results) == 1
        nodes = (await svc.get_tree(tree["id"]))["nodes"]
        assert len(nodes) == 3 and nodes[-1]["parent_node_id"] == nodes[0]["id"]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_scenario_requires_current_underlying_even_at_trigger(tmp_path):
    db = DatabaseService(str(tmp_path / "quotes.db"))
    try:
        svc, req, _ = await _stock_scenario(db)
        tree = await svc.create(req)
        for kind, stamp in [("unknown", NOW), ("frozen", NOW), ("live", None), ("live", NOW - timedelta(minutes=1))]:
            svc.engine.adapter.get_quote.return_value = QuoteSnapshot(last=96, market_data_type=kind, received_at=stamp)
            status = await svc.status(tree["id"])
            assert status.valid_until is None and status.underlying_price is None
            assert all(node.surface_state != "ready_for_confirmation" for node in status.nodes)
        svc.engine.adapter.get_quote.return_value = QuoteSnapshot(last=96, market_data_type="delayed", received_at=NOW)
        status = await svc.status(tree["id"])
        assert status.market_data_type == "delayed" and status.valid_until > NOW
        assert status.nodes[1].surface_state == "ready_for_confirmation"
        assert not await db.engine_order_refs()
    finally:
        await db.close()

NOW = datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc)


def _scenario_adapter(spot_holder: dict):
    metas = {
        416904: {"conid": 416904, "symbol": "SPX", "secType": "IND", "currency": "USD", "exchange": "CBOE"},
        8101: {"conid": 8101, "symbol": "SPX", "secType": "OPT", "currency": "USD", "multiplier": "100", "right": "P", "strike": 5980.0, "expiry": "20261208", "min_tick": 0.05},
        8102: {"conid": 8102, "symbol": "SPX", "secType": "OPT", "currency": "USD", "multiplier": "100", "right": "C", "strike": 5950.0, "expiry": "20261208", "min_tick": 0.05},
    }
    return SimpleNamespace(
        is_connected=lambda: True,
        contract_metadata=AsyncMock(side_effect=lambda cid: metas[cid]),
        get_quote=AsyncMock(side_effect=lambda cid, **_kw: (
            QuoteSnapshot(last=spot_holder["price"], market_data_type="live", received_at=NOW.isoformat())
            if cid == 416904
            else QuoteSnapshot(bid=11.0, ask=11.2, volume=300.0, greeks={"delta": -0.5 if cid == 8101 else 0.5, "impliedVol": 0.18})
        )),
        get_reconciliation=lambda: SimpleNamespace(positions=[], open_orders=[]),
    )


async def _seed_spx_plans(db: DatabaseService):
    plan_a = await db.save_engine_plan({
        "conid": 8101, "instrument": "option", "entry": "11.50", "risk_budget": "1500", "horizon": "intraday", "watching": True,
        "option_anchor": {"underlying_conid": 416904, "underlying_symbol": "SPX", "direction": "down",
                          "trigger_price": "5980", "target_price": "5950", "stop_price": "5995", "trigger_condition": "below"},
    }, now=NOW)
    plan_b = await db.save_engine_plan({
        "conid": 8102, "instrument": "option", "entry": "11.50", "risk_budget": "1500", "horizon": "intraday", "watching": True,
        "option_anchor": {"underlying_conid": 416904, "underlying_symbol": "SPX", "direction": "up",
                          "trigger_price": "5950", "target_price": "5980", "stop_price": "5935", "trigger_condition": "below"},
    }, now=NOW)
    return plan_a, plan_b


async def test_spx_breakdown_to_bounce_scenario_tree_surfaces_without_auto_trading(tmp_path):
    db = DatabaseService(str(tmp_path / "scenarios.db"))
    await db.initialize()
    try:
        spot_holder = {"price": 5979.0}
        plan_a, plan_b = await _seed_spx_plans(db)
        svc = ScenarioTreeService(PlanEngine(db, _scenario_adapter(spot_holder), now=lambda: NOW))
        tree = await svc.create(ScenarioTreeCreate(
            name="SPX 5980 Breakdown -> 5950 Bounce", underlying_conid=416904, underlying_symbol="SPX",
            primary_plan_id=plan_a["id"], primary_label="Breakdown Put (<5980)",
            branches=[ScenarioBranchCreate(plan_id=plan_b["id"], label="Bounce Call at 5950", branch_kind="on_target", trigger_price="5950", trigger_condition="at_level")],
        ))
        st1 = await svc.status(tree["id"])
        assert st1.order_submission is False and st1.nodes[0].surface_state == "ready_for_confirmation"
        assert st1.nodes[1].surface_state == "watching"

        spot_holder["price"] = 5950.0
        st2 = await svc.status(tree["id"])
        assert st2.order_submission is False and st2.nodes[1].surface_state == "ready_for_confirmation"
        assert st2.nodes[1].option_live["contracts_for_budget"] >= 1
    finally:
        await db.close()


async def test_scenario_store_rolls_back_missing_tree_and_rejects_cross_tree_parent(tmp_path):
    db = DatabaseService(str(tmp_path / "scenarios_guard.db"))
    await db.initialize()
    try:
        plan_a, plan_b = await _seed_spx_plans(db)
        svc = ScenarioTreeService(PlanEngine(db, _scenario_adapter({"price": 5980.0}), now=lambda: NOW))
        t1 = await svc.create(ScenarioTreeCreate(name="T1", underlying_conid=416904, underlying_symbol="SPX", primary_plan_id=plan_a["id"]))
        t2 = await svc.create(ScenarioTreeCreate(name="T2", underlying_conid=416904, underlying_symbol="SPX", primary_plan_id=plan_b["id"]))
        with pytest.raises(KeyError):
            await svc.add_branch("missing-tree", ScenarioBranchCreate(plan_id=plan_b["id"], label="B"))
        with pytest.raises(ValueError, match="Parent node"):
            await svc.add_branch(t2["id"], ScenarioBranchCreate(plan_id=plan_a["id"], label="Cross", parent_node_id=t1["nodes"][0]["id"]))
        assert len(await svc.list_trees()) == 2
    finally:
        await db.close()
