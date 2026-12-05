"""Tests for Scenario Trees (Primary Breakdown Put -> Ready Bounce Call Sub-Plan)."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from models.scenarios import ScenarioBranchCreate, ScenarioTreeCreate
from models.tws_execution_assistant import QuoteSnapshot
from services.db import DatabaseService
from services.plan_engine import PlanEngine
from services.scenario_trees import ScenarioTreeService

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
